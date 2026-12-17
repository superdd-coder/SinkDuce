"""Manage account-level AI configurations and stream isolated previews."""
from contextlib import aclosing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agent_workspace.preview_store import preview_store
from src.agent_workspace.models import (
    MAX_SKILL_ARCHIVE_BYTES, MAX_SKILL_FILES, AgentDraft, AgentSave, MissingSkillMetadata, PreviewRequest, SkillDraft,
    SkillGroupName, SkillMove,
)
from src.agent_workspace.service import AgentRuntime, resolve_provider, seed_builtin_skills, tool_catalog, tool_statuses, workspace_store
from src.api.routes.identity import require_module
from src.identity import can, get_actor, may_see_everything
from src.identity.roles import list_roles
from src.services import services
from src.db.sessions import SessionStore

router = APIRouter(prefix="/agent-workspace", dependencies=[Depends(require_module("chat"))])


def _can_publish(actor):
    return can(actor, "config.write", {})


def _save_error(exc):
    return HTTPException(403 if isinstance(exc, PermissionError) else 409, detail=str(exc))


def get_preset(agent_id):
    actor = get_actor()
    store = workspace_store()
    agent = store.get_agent(actor, agent_id)
    if agent is None:
        raise HTTPException(404, "Agent is unavailable")
    return store, agent


def _validate_draft(draft: AgentDraft, *, preview=False):
    if not set(draft.tool_ids) <= set(tool_catalog()):
        raise ValueError("An associated tool is unavailable")
    if preview:
        return
    if not set(draft.role_ids) <= {role.id for role in list_roles()}:
        raise ValueError("A sharing role is unavailable")


@router.get("")
def list_workspace():
    actor = get_actor()
    store = workspace_store()
    seed_builtin_skills(store)
    packs, loose = store.skill_layout(actor)
    return {
        "account_id": actor.id,
        "can_publish": _can_publish(actor),
        "can_manage_shared": may_see_everything(actor),
        "agents": store.list_agents(actor),
        "skills": store.list_skills(actor),
        "skill_packs": packs,
        "ungrouped_skill_ids": loose,
        "roles": [{"id": role.id, "name": role.name} for role in list_roles()],
        "tools": tool_statuses(),
    }


@router.get("/agents")
def list_agents():
    return workspace_store().list_agents(get_actor())


@router.get("/agents/{agent_id}")
def get_agent(agent_id: str):
    return get_preset(agent_id)[1]


@router.post("/agents", status_code=201)
@router.put("/agents/{agent_id}")
def save_agent(body: AgentSave, agent_id: str | None = None):
    actor = get_actor()
    draft = AgentDraft.model_validate(body.model_dump())
    try:
        _validate_draft(draft)
        if body.publish_skills and not _can_publish(actor):
            raise PermissionError("You do not have permission to publish skills")
        # Validate model availability before publishing any dependent skill.
        resolve_provider(draft)
        return workspace_store().save_agent(actor, draft, agent_id=agent_id,
                                            publish_skills=body.publish_skills,
                                            expected_revision=body.expected_revision)
    except (ValueError, PermissionError) as exc:
        raise _save_error(exc) from exc


@router.delete("/agents/{agent_id}", status_code=204)
def archive_agent(agent_id: str):
    try:
        actor = get_actor()
        workspace_store().archive_agent(actor, agent_id, can_manage_shared=may_see_everything(actor))
    except PermissionError as exc:
        raise _save_error(exc) from exc
    return Response(status_code=204)


@router.post("/skills", status_code=201)
@router.put("/skills/{skill_id}")
def save_skill(body: SkillDraft, skill_id: str | None = None):
    actor = get_actor()
    store = workspace_store()
    if body.global_visible and not _can_publish(actor):
        raise HTTPException(403, "You do not have permission to publish skills")
    try:
        return store.edit_skill(actor, skill_id, body) if skill_id else store.create_skill(actor, body)
    except PermissionError as exc:
        raise _save_error(exc) from exc


class SkillImport(BaseModel):
    markdown: str = Field(max_length=44_000)


@router.post("/skills/import", status_code=201)
def import_skill(body: SkillImport):
    try:
        return workspace_store().create_skill(get_actor(), SkillDraft.from_markdown(body.markdown))
    except MissingSkillMetadata as exc:
        raise HTTPException(422, {"code": "skill_metadata_required", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/skills/import-archive", status_code=201)
async def import_skill_archive(request: Request, bundle: bool = False,
                               name: str = Query(default="Imported Skills", max_length=100)):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_SKILL_ARCHIVE_BYTES:
            raise HTTPException(413, "Skill archive exceeds the upload limit")
        data.extend(chunk)
    try:
        drafts = SkillDraft.from_archive(bytes(data), bundle=bundle)
        if bundle:
            return workspace_store().install_skill_pack(get_actor(), name.strip() or "Imported Skills", drafts)
        return workspace_store().create_skill(get_actor(), drafts)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/skills/import-folder", status_code=201)
async def import_skill_folder(request: Request, bundle: bool = False,
                              name: str = Query(default="Imported Skills", max_length=100)):
    from starlette.datastructures import UploadFile
    from starlette.formparsers import MultiPartException, MultiPartParser

    class FolderTooLarge(MultiPartException):
        pass

    async def bounded_body():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_SKILL_ARCHIVE_BYTES + MAX_SKILL_FILES * 512:
                raise FolderTooLarge("Skill folder exceeds the upload limit")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_body(), max_files=MAX_SKILL_FILES, max_fields=0).parse()
    except FolderTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except MultiPartException as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        files = form.getlist("files")
        if not files or any(not isinstance(item, UploadFile) or not item.filename for item in files):
            raise ValueError("Choose a folder containing SKILL.md")
        if sum(item.size or 0 for item in files) > MAX_SKILL_ARCHIVE_BYTES:
            raise HTTPException(413, "Skill folder exceeds the upload limit")
        drafts = SkillDraft.from_folder(((item.filename, item.file) for item in files), bundle=bundle)
        if bundle:
            return workspace_store().install_skill_pack(get_actor(), name.strip() or "Imported Skills", drafts)
        return workspace_store().create_skill(get_actor(), drafts)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        await form.close()


class SkillState(BaseModel):
    enabled: bool | None


@router.put("/skills/{skill_id}/global", status_code=204)
def set_global_skill(skill_id: str, body: SkillState):
    if not _can_publish(get_actor()):
        raise HTTPException(403, "Managing global Skills requires configuration access")
    if body.enabled is None:
        raise HTTPException(422, "Choose whether to enable or disable this Skill")
    try:
        workspace_store().set_global_skill_enabled(skill_id, body.enabled)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(status_code=204)


@router.post("/skill-packs", status_code=201)
def create_skill_group(body: SkillGroupName):
    try:
        return workspace_store().save_group(get_actor(), body.name)
    except ValueError as exc:
        raise _save_error(exc) from exc


@router.put("/skill-packs/{pack_id}")
def rename_skill_group(pack_id: str, body: SkillGroupName):
    try:
        return workspace_store().save_group(get_actor(), body.name, pack_id)
    except (PermissionError, ValueError) as exc:
        raise _save_error(exc) from exc


@router.delete("/skill-packs/{pack_id}", status_code=204)
def dissolve_skill_group(pack_id: str):
    try:
        workspace_store().dissolve_group(get_actor(), pack_id)
    except PermissionError as exc:
        raise _save_error(exc) from exc
    return Response(status_code=204)


@router.put("/skill-order", status_code=204)
def move_skill_item(body: SkillMove):
    try:
        workspace_store().move_skill_item(get_actor(), body)
    except (PermissionError, ValueError) as exc:
        raise _save_error(exc) from exc
    return Response(status_code=204)


@router.put("/skill-packs/{pack_id}/account", status_code=204)
def set_pack_state(pack_id: str, body: SkillState):
    if body.enabled is None:
        raise HTTPException(422, "Choose whether to enable or disable this skill pack")
    try:
        workspace_store().set_skill_pack_state(get_actor(), pack_id, body.enabled)
    except PermissionError as exc:
        raise _save_error(exc) from exc
    return Response(status_code=204)


@router.get("/skill-discovery")
def discover_chat_skills(agent_id: str | None = None):
    store = workspace_store()
    actor = get_actor()
    preset = store.get_agent(actor, agent_id) if agent_id else None
    if agent_id and preset is None:
        raise HTTPException(404, "Agent is unavailable")
    runtime = AgentRuntime(store, actor, preset)
    return runtime.skill_catalog()


@router.put("/skills/{skill_id}/account", status_code=204)
def set_skill_state(skill_id: str, body: SkillState):
    try:
        workspace_store().set_skill_state(get_actor(), skill_id, body.enabled)
    except (ValueError, PermissionError) as exc:
        raise _save_error(exc) from exc
    return Response(status_code=204)


def _preview_session(location, actor):
    store = SessionStore(str(Path(location) / "sessions.db"))
    session = store.create_session(session_id=Path(location).name, created_by=actor)
    return store, session


@router.post("/previews/{preview_id}/attachments", status_code=201)
async def preview_attachment(preview_id: str, request: Request):
    from src.api.routes.chat_attachments import _parse
    from src.chat_attachments.models import MAX_FILE_BYTES
    from src.chat_attachments.service import capabilities
    from src.chat_attachments.store import for_sessions
    from src.chat_attachments.upload import check_envelope, stream_source

    actor = get_actor()
    check_envelope(request, MAX_FILE_BYTES)
    try:
        with preview_store().open(preview_id, actor.id, create=True, mutate=True) as location:
            sessions, session = _preview_session(location, actor.id)
            store = for_sessions(sessions)
            lease = store.resources.reserve(session.id, actor.id, MAX_FILE_BYTES)
            try:
                name, size = await stream_source(request, store.upload_path(lease), max_bytes=MAX_FILE_BYTES,
                                                 extensions=set(capabilities()["extensions"]))
                attachment = store.commit_upload(lease, name, size)
                await _parse(store, session.id, attachment.id, lease=lease)
                return store.get(session.id, attachment.id)
            finally:
                store.resources.abort(lease)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Preview is unavailable") from exc
    except ValueError as exc:
        raise _save_error(exc) from exc


@router.get("/previews/{preview_id}/files/{file_id}")
async def preview_file(preview_id: str, file_id: str):
    import asyncio
    from urllib.parse import quote

    from src.chat_attachments.store import for_sessions
    from src.chat_outputs.service import output_sources

    actor = get_actor()
    try:
        with preview_store().open(preview_id, actor.id) as location:
            sessions, session = _preview_session(location, actor.id)
            store = for_sessions(sessions)
            file = store.get(session.id, file_id)
            if not file or not file.generated:
                raise FileNotFoundError
            output_sources(file)
            data = await asyncio.to_thread(store.source_path(session.id, file_id).read_bytes)
    except (FileNotFoundError, PermissionError, ValueError) as exc:
        raise HTTPException(404, "Preview file is unavailable") from exc
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.filename)}"})


@router.delete("/previews/{preview_id}", status_code=204)
def discard_preview(preview_id: str):
    preview_store().discard(preview_id, get_actor().id)
    return Response(status_code=204)


@router.post("/preview")
async def preview(body: PreviewRequest):
    from src.chatbox.agent import ChatboxAgent
    from src.chatbox.stream_handler import ChatStreamHandler

    if (body.draft is None) == (body.agent_id is None):
        raise HTTPException(422, "Choose a draft or a saved agent")
    actor = get_actor()
    store = workspace_store()
    draft = body.draft if body.draft is not None else get_preset(body.agent_id)[1]
    try:
        _validate_draft(draft, preview=True)
        llm = resolve_provider(draft)
    except (ValueError, PermissionError) as exc:
        raise _save_error(exc) from exc
    base = services.chatbox_agent
    if base is None:
        raise HTTPException(503, "Chat agent is unavailable")
    runtime = AgentRuntime(store, actor, draft, preview=True)
    try:
        runtime.resolve_requested(body.message)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    if body.preview_id:
        try:
            with preview_store().open(body.preview_id, actor.id, create=True):
                pass
        except FileNotFoundError as exc:
            raise HTTPException(404, "Preview is unavailable") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    async def events():
        scope = preview_store().open(body.preview_id, actor.id, create=True, mutate=True) if body.preview_id else (
            TemporaryDirectory(prefix="sinkduce-agent-preview-")
        )
        try:
            with scope as directory:
                location = Path(directory)
                session_store, session = _preview_session(location, actor.id)
                if not body.preview_id:
                    for line in body.history:
                        session_store.add_message(session.id, line.role, line.content)
                runner = ChatboxAgent(session_store, llm, base._agentic, base._direct, base._system_prompt)
                runner._image_store_dir = location / "images"
                runner.workspace_runtime = runtime
                handler = ChatStreamHandler(runner)
                async with aclosing(handler.handle(session.id, body.message, thinking=False,
                                                   web_search_enabled=body.web_search_enabled,
                                                   attachment_ids=body.attachment_ids)) as stream:
                    async for event in stream:
                        yield event
        except (FileNotFoundError, ValueError) as exc:
            import json
            yield f"event: error\ndata: {json.dumps({'content': str(exc)})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
