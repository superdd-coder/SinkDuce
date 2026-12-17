import pytest

from src.agent_workspace.models import AgentDraft, SkillDraft
from src.agent_workspace.store import WorkspaceStore
from src.identity.actor import Actor


AUTHOR = Actor("author", "key", "editor")
READER = Actor("reader", "key", "reader")
OTHER = Actor("other", "key", "other")


def test_private_skill_needs_explicit_publication_with_shared_agent(tmp_path):
    store = WorkspaceStore(tmp_path / "agents.db")
    skill = store.create_skill(AUTHOR, SkillDraft(name="sample-skill", description="Sample", body="Use compact headings."))
    draft = AgentDraft(name="Sample", provider_id="provider", model="model",
                       scope="roles", role_ids=["reader"], skill_ids=[skill.id])
    with pytest.raises(ValueError, match="private"):
        store.save_agent(AUTHOR, draft)
    assert store.list_agents(AUTHOR) == []
    assert store.list_skills(READER) == []
    agent = store.save_agent(AUTHOR, draft, publish_skills=True)
    assert store.get_agent(READER, agent.id).id == agent.id
    assert store.get_agent(OTHER, agent.id) is None
    assert not store.list_skills(READER)[0].enabled
    store.set_skill_state(READER, skill.id, True)
    assert [item.id for item in store.active_skills(READER, agent.skill_ids)] == [skill.id]
    assert [item.id for item in store.active_skills(AUTHOR)] == [skill.id]
    store.set_skill_state(READER, skill.id, False)
    assert [item.id for item in store.active_skills(READER, agent.skill_ids)] == [skill.id]
    assert not store.active_skills(READER)
    assert [item.id for item in store.active_skills(AUTHOR)] == [skill.id]


def test_shared_agent_edits_are_owner_only_and_scope_revocation_is_live(tmp_path):
    store = WorkspaceStore(tmp_path / "agents.db")
    draft = AgentDraft(name="Sample", provider_id="provider", model="model", scope="global")
    agent = store.save_agent(AUTHOR, draft)
    with pytest.raises(PermissionError):
        store.save_agent(READER, draft, agent_id=agent.id)
    revised = store.save_agent(AUTHOR, draft.model_copy(update={"scope": "private"}), agent_id=agent.id)
    assert revised.revision == 2
    assert store.get_agent(READER, agent.id) is None


def test_import_rejects_invalid_name_and_reads_metadata():
    with pytest.raises(ValueError):
        SkillDraft.from_markdown("---\nname: ../sample\ndescription: Sample\n---\nInstructions")
    draft = SkillDraft.from_markdown("---\nname: sample\ndescription: Example\n---\nInstructions")
    assert (draft.name, draft.description, draft.body) == ("sample", "Example", "Instructions")


def test_runtime_rechecks_tool_scope_and_keeps_skill_body_out_of_history(tmp_path, monkeypatch):
    from src.agent_workspace import service
    monkeypatch.setattr(service, "disabled_tools", lambda: {"get_file"})
    store = WorkspaceStore(tmp_path / "agents.db")
    skill = store.create_skill(AUTHOR, SkillDraft(name="sample", description="Sample", body="Custom instruction"))
    draft = AgentDraft(name="Sample", provider_id="provider", model="model",
                       skill_ids=[skill.id], tool_ids=["get_file", "list_files"])
    preset = store.save_agent(AUTHOR, draft)
    runtime = service.AgentRuntime(store, AUTHOR, preset)
    assert runtime.allows("list_files")
    assert not runtime.allows("get_file")
    assert not runtime.allows("create_todo")
    assert "Custom instruction" not in runtime.prompt()
    assert "Custom instruction" in runtime.read_skill({"skill_id": skill.id})
    store.set_skill_state(AUTHOR, skill.id, False)
    assert "Custom instruction" in runtime.read_skill({"skill_id": skill.id})
    store.archive_agent(AUTHOR, preset.id)
    assert not runtime.allows("list_files")


def test_preview_uses_unsaved_instructions_and_simulates_mutations(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routes import agent_workspace as route
    from src.chatbox.agent import ChatboxAgent
    from src.db.sessions import SessionStore
    from src.identity.actor import Actor

    store = WorkspaceStore(tmp_path / "agents.db")
    actor = Actor()
    skill = store.create_skill(actor, SkillDraft(name="preview-skill", description="Example", body="Prefer short answers."))
    persisted = store.save_agent(actor, AgentDraft(name="Sample", provider_id="provider", model="model",
                                                  instructions="Saved instruction"))
    seen = []

    def complete(**kwargs):
        seen.append(kwargs)
        if len(seen) == 1:
            delta_call = SimpleNamespace(index=0, id="call_write", function=SimpleNamespace(
                name="create_note", arguments='{"collection":"example","title":"Draft","content":"Sample"}'))
            read_call = SimpleNamespace(index=1, id="call_skill", function=SimpleNamespace(
                name="load_agent_skill", arguments=f'{{"skill_id":"{skill.id}"}}'))
            delta = SimpleNamespace(content=None, reasoning_content=None, tool_calls=[delta_call, read_call])
            finish_reason = "tool_calls"
        else:
            delta = SimpleNamespace(content="Preview finished", reasoning_content=None, tool_calls=None)
            finish_reason = "stop"
        return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish_reason)])])

    llm = SimpleNamespace(_model="model", _client=SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete))))
    sessions = SessionStore(str(tmp_path / "main.db"))
    monkeypatch.setattr(route, "workspace_store", lambda: store)
    monkeypatch.setattr(route, "resolve_provider", lambda _: llm)
    monkeypatch.setattr(route.services, "chatbox_agent", ChatboxAgent(sessions, llm, None))
    app = FastAPI()
    app.include_router(route.router)

    draft = AgentDraft(name="Sample", provider_id="provider", model="model", instructions="Unsaved instruction",
                       skill_ids=[skill.id], tool_ids=["create_note"])
    response = TestClient(app).post("/agent-workspace/preview", json={
        "draft": draft.model_dump(), "message": "Preview this", "history": [],
    })
    assert response.status_code == 200
    assert "Preview finished" in response.text
    assert "preview_only" in response.text
    assert "Prefer short answers." not in response.text
    assert any("Prefer short answers." in str(message.get("content")) for message in seen[1]["messages"])
    assert "Unsaved instruction" in seen[0]["messages"][0]["content"]
    assert "Saved instruction" not in seen[0]["messages"][0]["content"]
    assert [tool["function"]["name"] for tool in seen[0]["tools"]].count("load_agent_skill") == 1
    assert store.get_agent(actor, persisted.id).instructions == "Saved instruction"
    assert not sessions.list_sessions()


def test_skill_package_limits_resources_to_its_own_directory():
    from io import BytesIO
    from zipfile import ZipFile

    def package(resource):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("example/SKILL.md", "---\nname: example\ndescription: Example\n---\nRead the guide.")
            archive.writestr(f"example/{resource}", "Additional guidance")
        return data.getvalue()

    skill = SkillDraft.from_archive(package("references/guide.md"))
    assert skill.resources == {"references/guide.md": "Additional guidance"}
    with pytest.raises(ValueError, match="path"):
        SkillDraft.from_archive(package("references/../outside.md"))


def test_chats_resolve_agent_configuration_without_changing_default_model(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.agent_workspace import service
    from src.api.routes import sessions as route
    from src.chatbox.agent import ChatboxAgent
    from src.db.sessions import SessionStore

    workspace = WorkspaceStore(tmp_path / "agents.db")
    actor = Actor()
    skill = workspace.create_skill(actor, SkillDraft(name="example", description="Example", body="Resource text"))
    preset = workspace.save_agent(actor, AgentDraft(name="Draft", provider_id="provider", model="agent-model",
                                                    instructions="Preset instruction", tool_ids=["list_files"]))

    calls = []

    def provider(model):
        def complete(**kwargs):
            calls.append(kwargs)
            delta = SimpleNamespace(content="Answer", reasoning_content=None, tool_calls=None)
            return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason="stop")])])
        return SimpleNamespace(_model=model, _client=SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=complete))))

    sessions = SessionStore(str(tmp_path / "main.db"))
    selected = sessions.create_session()
    normal = sessions.create_session()
    default = ChatboxAgent(sessions, provider("base-model"), None)
    monkeypatch.setattr(service, "workspace_store", lambda: workspace)
    monkeypatch.setattr(service, "resolve_provider", lambda _: provider("agent-model"))
    monkeypatch.setattr(route.services, "chatbox_agent", default)
    monkeypatch.setattr(route.services, "session_store", sessions)
    app = FastAPI()
    app.include_router(route.router)

    with TestClient(app) as client:
        custom = client.post(f"/sessions/{selected.id}/messages", json={"agent_id": preset.id, "content": "Custom"})
        ordinary = client.post(f"/sessions/{normal.id}/messages", json={"content": "/example Standard"})
        blocked = client.post(f"/sessions/{selected.id}/messages", json={"agent_id": preset.id, "content": "/example Custom"})
        assert blocked.status_code == 422
        assert len(calls) == 2
        invalid = client.post(f"/sessions/{selected.id}/messages", json={
            "agent_id": preset.id, "model": "base-model", "content": "Mixed selection",
        })

    assert custom.status_code == ordinary.status_code == 200
    assert invalid.status_code == 422
    assert calls[0]["model"] == "agent-model"
    assert "Preset instruction" in calls[0]["messages"][0]["content"]
    assert {tool["function"]["name"] for tool in calls[0]["tools"]} == {"list_files"}
    assert calls[1]["model"] == "base-model"
    assert "Preset instruction" not in calls[1]["messages"][0]["content"]
    assert skill.id in calls[1]["messages"][0]["content"]
    assert "Resource text" not in calls[1]["messages"][0]["content"]
    assert any("Resource text" in message["content"] for message in calls[1]["messages"] if message["role"] == "user")
    assert sessions.get_messages(normal.id)[0].metadata["skills"] == [{"id": skill.id, "name": "example"}]
    assert default._llm._model == "base-model"
    assert sessions.get_session(selected.id).config["agent_id"] == preset.id
    assert sessions.get_messages(selected.id)[0].metadata["agent"]["revision"] == preset.revision


def test_unpublished_skill_preserves_membership_without_disclosing_private_content(tmp_path):
    store = WorkspaceStore(tmp_path / "agents.db")
    draft = SkillDraft(name="visible-skill", description="Sample", body="Shared instruction", global_visible=True)
    skill = store.create_skill(AUTHOR, draft)
    store.set_skill_state(READER, skill.id, True)
    store.edit_skill(AUTHOR, skill.id, draft.model_copy(update={
        "global_visible": False, "body": "Private revision",
    }))
    row = store.list_skills(READER)[0]
    assert row.joined and not row.enabled and not row.available
    assert "Private revision" not in row.model_dump_json()
    assert store.active_skills(READER) == []
    store.set_skill_state(READER, skill.id, None)
    assert store.list_skills(READER) == []


def test_builtin_skills_are_available_to_join_and_account_opt_in_is_retained(tmp_path):
    from src.agent_workspace.service import seed_builtin_skills

    store = WorkspaceStore(tmp_path / "agents.db")
    seed_builtin_skills(store)
    starter = store.list_skills(READER)[0]
    assert starter.global_visible and not starter.enabled
    store.set_skill_state(READER, starter.id, True)
    seed_builtin_skills(store)
    assert [skill.id for skill in store.active_skills(READER)] == [starter.id]
    assert store.active_skills(OTHER) == []


def test_skill_markdown_accepts_editor_bom_and_leading_blank_lines():
    draft = SkillDraft.from_markdown("\ufeff\r\n\r\n---\r\nname: sample\r\ndescription: Example\r\n---\r\nSteps.")
    assert (draft.name, draft.body) == ("sample", "Steps.")


def test_folder_import_retains_relative_resources_and_reports_unsupported_files(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routes import agent_workspace as route

    monkeypatch.setattr(route, "workspace_store", lambda: WorkspaceStore(tmp_path / "agents.db"))
    app = FastAPI()
    app.include_router(route.router)
    base = [("files", ("sample/SKILL.md", b"---\nname: sample\ndescription: Example\n---\nRead the guide."))]
    files = base + [
        ("files", ("sample/references/topics/guide.md", b"Additional guidance")),
        ("files", ("sample/assets/layout.pptx", b"")),
        ("files", ("sample/scripts/example.py", b"")),
    ]
    with TestClient(app) as client:
        result = client.post("/agent-workspace/skills/import-folder", files=files)
        assert result.status_code == 201
        assert result.json()["resources"] == {"references/topics/guide.md": "Additional guidance"}
        assert result.json()["requires_scripts"]
        assert result.json()["ignored_files"] == ["assets/layout.pptx"]
        invalid = client.post("/agent-workspace/skills/import-folder",
                              files=base + [("files", ("sample/references/../outside.md", b"Sample"))])
        assert invalid.status_code == 422
        plain = client.post("/agent-workspace/skills/import", json={"markdown": "# Plain instructions"})
        assert plain.status_code == 422
        assert plain.json()["detail"]["code"] == "skill_metadata_required"


def test_importing_skill_pack_discovers_each_manifest_and_keeps_resources_local(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routes import agent_workspace as route

    monkeypatch.setattr(route, "workspace_store", lambda: WorkspaceStore(tmp_path / "agents.db"))
    app = FastAPI()
    app.include_router(route.router)
    files = [
        ("files", ("workflows/skills/check/SKILL.md", b"---\nname: check\ndescription: Verify totals\n---\nCheck values.")),
        ("files", ("workflows/skills/check/references/guide.md", b"Check guide")),
        ("files", ("workflows/skills/report/SKILL.md", b"---\nname: report\ndescription: Write reports\n---\nWrite the report.")),
        ("files", ("workflows/skills/report/references/guide.md", b"Report guide")),
    ]
    with TestClient(app) as client:
        response = client.post("/agent-workspace/skills/import-folder?bundle=true&name=workflows", files=files)
        assert response.status_code == 201
        result = response.json()
        assert result["pack"]["name"] == "workflows"
        assert set(result["pack"]["skill_ids"]) == {skill["id"] for skill in result["skills"]}
        assert [skill["resources"]["references/guide.md"] for skill in result["skills"]] == ["Check guide", "Report guide"]
        pack_id = result["pack"]["id"]
        assert client.put(f"/agent-workspace/skill-packs/{pack_id}/account", json={"enabled": False}).status_code == 204
        workspace = client.get("/agent-workspace").json()
        assert not any(skill["enabled"] for skill in workspace["skills"] if skill["id"] in result["pack"]["skill_ids"])


def test_explicit_skill_is_resolved_within_the_current_agent(tmp_path, monkeypatch):
    from src.agent_workspace import service
    monkeypatch.setattr(service, "disabled_tools", lambda: set())
    store = WorkspaceStore(tmp_path / "agents.db")
    skill = store.create_skill(AUTHOR, SkillDraft(name="sample", description="Example", body="Exact instruction."))
    runtime = service.AgentRuntime(store, AUTHOR)
    assert "Exact instruction." not in runtime.prompt()
    assert runtime.resolve_requested("$sample Prepare the report.") == [skill.id]
    assert runtime.resolve_requested("Price: $sample") == []
    assert "Exact instruction." in runtime.explicit_context([skill.id])
    restricted = service.AgentRuntime(store, AUTHOR, AgentDraft(name="Example", provider_id="p", model="m"))
    with pytest.raises(ValueError, match="sample"):
        restricted.resolve_requested("$sample Prepare the report.")


def test_tool_catalog_groups_registered_tools_by_user_facing_feature():
    from src.agent_workspace.service import tool_statuses

    features = {row["id"]: row.get("feature_id") for row in tool_statuses()}
    assert all(features.values())
    assert {features[name] for name in (
        "run_python_analysis", "publish_analysis_files", "list_conversation_files",
    )} == {"code"}
    assert {features["generate_office_file"], features["create_report"]} == {"documents"}


def test_shared_package_is_independent_of_personal_skills_and_revocable(tmp_path, monkeypatch):
    import json
    from io import BytesIO
    from zipfile import ZipFile
    from src.agent_workspace import service

    monkeypatch.setattr(service, "disabled_tools", lambda: set())
    store = WorkspaceStore(tmp_path / "skills.db")
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("SKILL.md", "---\nname: example\ndescription: Example\n---\nRun the script.")
        archive.writestr("scripts/render.py", "print(42)")
        archive.writestr("assets/layout.xlsx", b"\x00\xff")
        archive.writestr("references/guide.md", "Read this.")
    skill = store.create_skill(AUTHOR, SkillDraft.from_archive(package.getvalue()))
    draft = AgentDraft(name="Example", provider_id="p", model="m", scope="global",
                       skill_ids=[skill.id], tool_ids=["run_python_analysis"])
    agent = store.save_agent(AUTHOR, draft, publish_skills=True)
    runtime = service.AgentRuntime(store, READER, agent)
    assert not service.AgentRuntime(store, READER).skills
    assert "scripts/render.py" in json.loads(runtime.read_skill({"skill_id": skill.id}))["workspace_files"]
    assert store.package_files(skill.id)["assets/layout.xlsx"] == b"\x00\xff"
    store.edit_skill(AUTHOR, skill.id, SkillDraft(name="example", description="Example", body="Revised"))
    assert store.package_files(skill.id)["assets/layout.xlsx"] == b"\x00\xff"
    assert "error" in json.loads(runtime.read_skill({"skill_id": skill.id}))
    assert not service.AgentRuntime(store, READER, agent).skills


def test_global_skill_block_applies_to_agents_and_default_chat(tmp_path, monkeypatch):
    from src.agent_workspace import service
    monkeypatch.setattr(service, "disabled_tools", lambda: set())
    store = WorkspaceStore(tmp_path / "agents.db")
    skill = store.create_skill(AUTHOR, SkillDraft(name="sample", description="Sample", body="Example", global_visible=True))
    agent = store.save_agent(AUTHOR, AgentDraft(name="Example", provider_id="p", model="m",
                                               scope="global", skill_ids=[skill.id]))
    runtime = service.AgentRuntime(store, READER, agent)
    runtime.explicit_context([skill.id])
    store.set_global_skill_enabled(skill.id, False)
    assert not store.active_skills(AUTHOR)
    assert not store.active_skills(READER, agent.skill_ids)
    with pytest.raises(PermissionError):
        runtime.check_loaded()
    store.set_global_skill_enabled(skill.id, True)
    assert store.active_skills(AUTHOR)
    assert store.active_skills(READER, agent.skill_ids)


def test_folder_upload_preserves_package_bytes_and_limits_global_controls(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routes import agent_workspace as route

    workspace = WorkspaceStore(tmp_path / "workspace.db")
    monkeypatch.setattr(route, "workspace_store", lambda: workspace)
    monkeypatch.setattr(route, "get_actor", lambda: AUTHOR)
    app = FastAPI()
    app.include_router(route.router)
    with TestClient(app) as client:
        response = client.post("/agent-workspace/skills/import-folder?bundle=true", files=[
            ("files", ("example/SKILL.md", b"---\nname: example\ndescription: Demo\n---\nProcess the template.")),
            ("files", ("example/assets/layout.docx", b"\xff\x00")),
            ("files", ("example/scripts/build.py", b"print(3)")),
            ("files", ("example/scripts/unknown.js", b"unused")),
        ])
        assert response.status_code == 201
        skill = response.json()["skills"][0]
        assert skill["ignored_files"] == ["scripts/unknown.js"]
        assert workspace.package_files(skill["id"]) == {"assets/layout.docx": b"\xff\x00", "scripts/build.py": b"print(3)"}
        assert "print(3)" not in response.text
        monkeypatch.setattr(route, "_can_publish", lambda actor: True)
        path = "/agent-workspace/skills/" + skill["id"]
        assert client.put(path, json={**skill, "global_visible": True}).status_code == 200
        monkeypatch.setattr(route, "_can_publish", lambda actor: False)
        assert client.put(path + "/global", json={"enabled": False}).status_code == 403
        monkeypatch.setattr(route, "_can_publish", lambda actor: True)
        assert client.put(path + "/global", json={"enabled": False}).status_code == 204
        assert client.get("/agent-workspace/skill-discovery").json() == []


def test_slash_commands_follow_scoped_discovery_and_recheck_permissions(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.agent_workspace import service
    from src.api.routes import agent_workspace as route

    store = WorkspaceStore(tmp_path / "workspace.db")
    monkeypatch.setattr(route, "workspace_store", lambda: store)
    monkeypatch.setattr(route, "get_actor", lambda: AUTHOR)
    monkeypatch.setattr(service, "disabled_tools", lambda: set())
    first, second = [store.create_skill(AUTHOR, SkillDraft(name=name, description="Sample", body="Draft a diagram.", global_visible=True))
                     for name in ("layout", "ink-mix")]
    store.set_skill_state(AUTHOR, second.id, False)
    preset = store.save_agent(AUTHOR, AgentDraft(name="Editor", provider_id="p", model="m", skill_ids=[second.id]))
    app = FastAPI()
    app.include_router(route.router)
    path = "/agent-workspace/skill-discovery"
    with TestClient(app) as client:
        assert [item["id"] for item in client.get(path).json()] == [first.id]
        scoped = path + "?agent_id=" + preset.id
        assert [item["id"] for item in client.get(scoped).json()] == [second.id]
        assert client.get(path + "?agent_id=unknown").status_code == 404
        runtime = service.AgentRuntime(store, AUTHOR, preset)
        assert runtime.resolve_requested("  /ink-mix $ink-mix Sketch") == [second.id]
        assert runtime.resolve_requested("See /ink-mix") == []
        assert runtime.resolve_requested("/ink-mix/input.png") == []
        with pytest.raises(ValueError, match="layout"):
            runtime.resolve_requested("/layout Sketch")
        with pytest.raises(ValueError, match="ink-mix"):
            service.AgentRuntime(store, AUTHOR).resolve_requested("/ink-mix Sketch")
        store.set_global_skill_enabled(second.id, False)
        assert client.get(scoped).json() == []
        with pytest.raises(ValueError, match="ink-mix"):
            service.AgentRuntime(store, AUTHOR, preset).resolve_requested("/ink-mix Sketch")
