"""Transfer explicitly selected conversation files to an ephemeral analysis job."""

from __future__ import annotations

import asyncio
import json
import os
import re
from contextlib import suppress
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from src.analysis_workspace.protocol import MAX_CODE, MAX_FILE, WorkspaceLost, request, safe_name, safe_output_path
from src.chat_attachments.store import for_sessions
from src.chat_outputs.service import output_sources, publish_output, reference
from src.chatbox.history_access import ChatSources
from src.identity import get_actor

LIST_FILES = "list_conversation_files"
RUN_PYTHON = "run_python_analysis"
PUBLISH_FILES = "publish_analysis_files"
ANALYSIS_TOOL_NAMES = frozenset({RUN_PYTHON, PUBLISH_FILES})
OFFICE_SUFFIXES = (".pptx", ".docx", ".xlsx")


def is_delivery_retry(message: str) -> bool:
    return bool(re.fullmatch(
        r"\s*(?:(?:请|麻烦|帮我|再|直接|重新|继续|把|上次的|文件|附件|一下|给我|为什么不能)*"
        r"(?:生成|交付|下载|输出|导出|发送|发给我|重试|重做|做|来|试|继续)(?:文件|一下|一次|一遍|一份|附件|给我|吧|呢)*"
        r"|(?:please )?(?:(?:attach|send|export|deliver|regenerate|redo|make) (?:it|the file)(?: again)?"
        r"|try again|retry|continue))\s*[?？。.!！]?\s*",
        message, re.IGNORECASE,
    ))


def skip_automatic_delivery(message: str) -> bool:
    return bool(re.search(
        r"不要|不用|无需|禁止|暂不|先不|不(?:发|生成|输出|导出|交付)|别(?:发|生成|输出)|大纲|仅预览|只看|确认后|通过后|"
        r"\b(?:not|never|without|outline|preview only|only after|until|don['’]t|no files?)\b",
        message, re.IGNORECASE,
    ))


def requests_file(message: str) -> bool:
    """A download request can leave the choice of Office format to the agent."""
    return bool(re.search(
        r"(?:下载|交付|导出|附件|发给我|(?:输出|制作|生成|做成).{0,24}文件)"
        r"|\b(?:attach|deliver|downloadable|export|send me (?:a|the) file)\b", message, re.IGNORECASE,
    ))


def checked_delivery_text(content: str, message: str) -> str:
    """A workspace listing is not proof of a downloadable attachment."""
    if re.search(
        r"已(?:经)?(?:成功)?(?:生成|附上|发布|交付|上传|保存|挂载)|可(?:以)?(?:直接)?下载|点击下载|"
        r"\b(?:attached|published|download (?:it|here|the)|(?:file|deck|workbook|presentation) is ready)\b",
        content, re.IGNORECASE,
    ):
        return ("本轮未附上可下载的文件。" if any("\u4e00" <= ch <= "\u9fff" for ch in message)
                else "No downloadable file was attached in this turn.")
    return content


def requested_office_output(message: str) -> str:
    """Only recover a single clearly requested Office format. Explicit tool calls handle other cases."""
    if skip_automatic_delivery(message):
        return ""
    if not re.search(r"做|制作|生成|创建|给我|输出|导出|交付|保存|下载|"
                     r"\b(?:build|make|create|generate|produce|export|attach|deliver|prepare|save)\b", message, re.IGNORECASE):
        return ""
    formats = {
        ".pptx": r"pptx?|powerpoint|presentation|slide deck|deck|演示文稿|幻灯片",
        ".docx": r"docx|word",
        ".xlsx": r"xlsx|excel|workbook|工作簿|财务模型|财务建模|financial model",
    }
    matches = [ext for ext, pattern in formats.items()
               if re.search(rf"(?<![a-z])(?:{pattern})(?![a-z])", message, re.IGNORECASE)]
    return matches[0] if len(matches) == 1 else ""


# Keep a safe diagnostic in chat history. Full tracebacks are available to the
# model within the current turn and can contain user data or generated source.
_FAILURE_HINTS = {
    "ModuleNotFoundError": "A required Python module could not be imported. Use a workspace module or a package installed in the runner.",
    "ImportError": "Python could not import a module or symbol. Check its name and dependencies.",
    "FileNotFoundError": "An input or intermediate file was missing. Use the exact staged path or create the file in this turn.",
    "PermissionError": "Python could not access a file at the requested path. Write output files in /work.",
    "KeyError": "The code looked up a key or column that was missing.",
    "ValueError": "A value or its format was invalid for the operation.",
    "TypeError": "The operation received an incompatible type or argument.",
    "NameError": "A name was undefined in this step. Python variables reset between steps.",
    "SyntaxError": "The step contains invalid Python syntax.",
    "IndentationError": "The Python code contains inconsistent indentation.",
    "IndexError": "The code accessed a position outside the available data.",
    "ZeroDivisionError": "The code tried to divide by zero.",
    "AssertionError": "A check in the Python code failed.",
}


def analysis_diagnostic(returncode: int, output: str) -> str:
    lines = re.findall(r'File "<analysis>", line (\d{1,6})\b', output)
    location = f" (line {lines[-1]})" if lines else ""
    for line in reversed(output.splitlines()):
        failure = re.match(r"^ImportError: cannot import name '([A-Za-z_]\w{0,63})' from '([A-Za-z_][\w.]{0,95})'", line)
        if failure:
            return f"ImportError: {failure[2]} does not export {failure[1]}. Check the import path and version."
        missing = re.match(r"^ModuleNotFoundError: No module named '([A-Za-z_][\w.]{0,95})'", line)
        if missing:
            return f"ModuleNotFoundError: {missing[1]} is unavailable. Use an installed package."
        found = re.match(r"^([A-Za-z]+Error)(?::|$)", line)
        if found and (name := found[1]) in _FAILURE_HINTS:
            return f"{name}: {_FAILURE_HINTS[name]}{location}"
    return f"Python exited with code {returncode} without a recognizable exception."


def socket_path():
    location = os.environ.get("SINKDUCE_ANALYSIS_SOCKET", "").strip()
    path = Path(location) if location else None
    return path if path and path.is_absolute() and path.is_socket() else None


def conversation_files(sessions, sid):
    store = for_sessions(sessions)
    files = []
    for attachment in store.list(sid):
        if attachment.status != "ready" or not (attachment.bound or attachment.generated):
            continue
        try:
            output_sources(attachment)
        except PermissionError:
            continue
        files.append({**reference(attachment), "generated": bool(attachment.generated)})
    return files


class AnalysisTurn:
    def __init__(self, sessions, sid):
        self.sessions = sessions
        self.sid = sid
        self.path = socket_path()
        self.actor = get_actor()
        self.job: str | None = None
        self.lost_job: str | None = None
        self.timed_out_steps: set[bytes] = set()
        self.repeated_timeout = False
        # None disables recovery. An empty preference still captures a single Office candidate.
        self.requested_suffix: str | None = None
        self.office_files: list[str] = []
        self.workspace_files: list[str] = []
        self.files_truncated = False
        self.unchanged_checkpoint_steps = 0
        self.checkpoint: tuple[str, bytes] | None = None
        self.image = ""
        self.runtime = None
        self.staged_skills: set[str] = set()
        self.state: bytes | None = None
        self.output_review_id = ""
        self.output_review_blocked = False
        self.output_previews = {}
        self.preview_ranges = set()
        self.preview_pages = {}
        self.preview_remaining = set()
        self.inputs: dict[str, str] = {}
        self.scripts: list[str] = []
        self._failed_steps: dict[str, str] = {}
        self.last_failure = ""
        self.rejected_retries = 0
        self.sources = ChatSources()
        self.evidence_files: dict[str, str] = {}
        self.evidence_payloads: dict[str, bytes] = {}
        self.origin = sessions.get_session(sid)

    async def _call(self, operation, **payload):
        if self.path is None:
            raise ValueError("Analysis is unavailable on this installation")
        try:
            return await request(self.path, operation, **({"job": self.job} if self.job else {}), **payload)
        except WorkspaceLost:
            self.lost_job, self.job = self.job, None
            self.staged_skills.clear()
            raise

    def check(self):
        current = self.sessions.get_session(self.sid)
        if (current is None or self.origin is None or
                (current.created_at, current.created_by) != (self.origin.created_at, self.origin.created_by)):
            raise PermissionError("Conversation is no longer available")
        self.sources.require_current()
        if self.runtime is not None:
            self.runtime.check_loaded()

    async def close(self):
        if self.job is not None:
            with suppress(ValueError):
                await self._call("close", timeout=15)
            self.job = None
            self.staged_skills.clear()

    def _scope(self):
        preset = self.runtime.preset if self.runtime else None
        if preset is None:
            return "model"
        if hasattr(preset, "revision"):
            return f"{preset.id}:{preset.revision}"
        return "preview:" + sha256(preset.model_dump_json().encode()).hexdigest()

    def _restore_state(self):
        saved = self.sessions.analysis_state(self.sid, self.actor.id, self._scope())
        if not saved:
            return b""
        access, data = saved
        sources = ChatSources()
        sources.include(access["sources"])
        try:
            sources.require_current()
        except PermissionError:
            return b""
        if access["skills"]:
            current = self.runtime.current_skills() if self.runtime else {}
            if any(key not in current or current[key].revision != revision
                   for key, revision in access["skills"].items()):
                return b""
            self.runtime.loaded.update(access["skills"])
        self.sources.include(sources.metadata())
        return data

    def _save_state(self, data):
        if not data or data == self.state:
            return
        try:
            value = json.loads(data)
        except (ValueError, RecursionError):
            return
        if not isinstance(value, dict):
            return
        skills = {key: self.runtime.skills[key].revision for key in self.runtime.loaded} if self.runtime else {}
        access = {"sources": self.sources.metadata(), "skills": skills}
        self.sessions.save_analysis_state(self.sid, self.actor.id, self._scope(), access, data)
        self.state = data

    async def _stage_skills(self):
        runtime = self.runtime
        if runtime is None or not runtime.loaded:
            return
        if not runtime.allows(RUN_PYTHON):
            raise PermissionError("Code execution is unavailable")
        for skill_id in sorted(runtime.loaded - self.staged_skills):
            skill = runtime.skills[skill_id]
            files = runtime.store.package_files(skill_id)
            if set(files) != set(skill.package_paths) or files.keys() & skill.resources.keys():
                raise ValueError("Skill files are missing or conflict with text resources")
            buffer = BytesIO()
            with ZipFile(buffer, "w") as archive:
                description = json.dumps(skill.description, ensure_ascii=False)
                manifest = f"---\nname: {skill.name}\ndescription: {description}\n---\n{skill.body}"
                archive.writestr("SKILL.md", manifest)
                for path, content in {**files, **skill.resources}.items():
                    archive.writestr(path, content)
            await self._call("skill", skill_id=skill_id, payload=buffer.getvalue())
            self.staged_skills.add(skill_id)

    async def _inputs(self, ids, evidence_ids, evidence):
        store = for_sessions(self.sessions)
        staged = []
        for file_id in ids:
            file = store.get(self.sid, file_id)
            if not file or file.status != "ready" or not (file.bound or file.generated):
                raise ValueError("An input is unavailable in this conversation")
            output_sources(file)
            if file.generated:
                self.sources.include(file.generated.get("source", {}))
            if file_id in self.inputs:
                continue
            if file.size > MAX_FILE:
                raise ValueError("An input exceeds the size limit")
            name = Path(file.filename)
            stem = name.stem.encode("utf-8")[:152].decode("utf-8", errors="ignore")
            target = safe_name(f"{file.id[:12]}-{stem}{name.suffix[:16]}")
            staged.append((file_id, target, file.size))
        if sum(size for _, _, size in staged) > 100 * 1024**2:
            raise ValueError("Selected inputs exceed the workspace size limit")
        records = {record["id"]: record for record in evidence.records()}
        selected = []
        for evidence_id in evidence_ids:
            if evidence_id not in records:
                raise ValueError("A selected evidence excerpt is unavailable")
            selected.append(records[evidence_id])
        self.sources.include(evidence.sources.metadata())
        self.sources.include(selected)
        self.check()
        for file_id, name, _ in staged:
            data = await asyncio.to_thread(store.source_path(self.sid, file_id).read_bytes)
            await self._call("input", filename=name, payload=data)
            self.inputs[file_id] = f"/inputs/{name}"
        if selected:
            current = json.dumps(selected, ensure_ascii=False).encode("utf-8")
            digest = sha256(current).hexdigest()[:16]
            if digest not in self.evidence_files:
                name = f"evidence-{digest}.json"
                await self._call("input", filename=name, payload=current)
                self.evidence_files[digest] = f"/inputs/{name}"
                self.evidence_payloads[name] = current

    @staticmethod
    def _ids(raw, limit, max_length=200):
        if (not isinstance(raw, list) or len(raw) > limit or
                any(not isinstance(item, str) or not 1 <= len(item) <= max_length for item in raw)):
            raise ValueError("Select a bounded list of files or evidence excerpts")
        return list(dict.fromkeys(raw))

    async def run(self, args, evidence, *, check=None):
        staging = args.get("stage_only") is True
        code = args.get("code")
        payload = b""
        if not staging:
            if not isinstance(code, str) or not code.strip():
                raise ValueError("Provide non-empty Python code, or use stage_only to prepare the inputs.")
            payload = code.encode("utf-8")
            if len(payload) > MAX_CODE:
                raise ValueError(
                    f"Python source is {len(payload):,} bytes. The per-step limit is {MAX_CODE:,} bytes. "
                    "Split the script into smaller steps and save intermediate data in /work. "
                    "Pass large data through staged inputs instead of embedding it in code."
                )
        ids = self._ids(args.get("input_ids", []), 10)
        evidence_ids = self._ids(args.get("evidence_ids", []), 12)
        code_digest = sha256(payload).digest()
        if code_digest in self.timed_out_steps:
            self.repeated_timeout = True
            raise ValueError("This code already timed out. Split it into shorter steps before trying again.")
        self.check()
        if check:
            check()
        if self.job is None:
            self.job = uuid4().hex
            try:
                response, _ = await self._call("start", actor=self.actor.id, wait=True)
                self.image = response["image"]
                if self.lost_job:
                    # Re-authorize and stage original inputs, never replay arbitrary Python.
                    prior = self.inputs
                    self.inputs = {}
                    try:
                        await self._inputs(list(prior), [], evidence)
                        for name, data in self.evidence_payloads.items():
                            await self._call("input", filename=name, payload=data)
                    except (ValueError, PermissionError, OSError):
                        self.inputs = prior
                        raise
                    self.scripts.clear()
                    self.workspace_files.clear()
                    self._failed_steps.clear()
                    self.last_failure = ""
                    self.rejected_retries = 0
                    self.checkpoint = None
                    self.lost_job = None
            except (ValueError, PermissionError, OSError):
                await self.close()
                raise
        if self.state is None:
            self.state = self._restore_state()
        await self._stage_skills()
        await self._inputs(ids, evidence_ids, evidence)
        self.check()
        if check:
            check()
        if staging:
            return {"inputs": self.inputs, "evidence_files": list(self.evidence_files.values())}
        # New staged data may make an otherwise identical retry valid.
        input_state = json.dumps([sorted(self.inputs.items()), sorted(self.evidence_files), sorted(self.staged_skills)], ensure_ascii=False)
        signature = sha256(payload.rstrip() + b"\0" + input_state.encode()).hexdigest()
        if signature in self._failed_steps:
            self.rejected_retries += 1
            self.last_failure = self._failed_steps[signature]
            raise ValueError(f"Unchanged step skipped. This code already failed with unchanged inputs. {self.last_failure}")
        try:
            result, state = await self._call("run", state_size=len(self.state), payload=self.state + payload)
        except WorkspaceLost as exc:
            if "timed out" in str(exc):
                self.timed_out_steps.add(code_digest)
            raise WorkspaceLost(
                f"{str(exc).rstrip('.')}. The next step starts a fresh workspace with staged inputs and saved state. "
                "Rebuild temporary files using shorter steps."
            ) from None
        try:
            self.check()
            if check:
                check()
        except PermissionError:
            await self.close()
            raise
        output = {key: result[key] for key in ("returncode", "text", "files")} | {
            "inputs": self.inputs, "evidence_files": list(self.evidence_files.values()),
        }
        self.workspace_files = list(result["files"])
        self.files_truncated = bool(result.get("files_truncated"))
        if self.files_truncated:
            output["files_truncated"] = True
        self.office_files = [name for name in self.workspace_files if name.lower().endswith(OFFICE_SUFFIXES)]
        if self.office_files:
            output["file_status"] = "workspace_only"
        if result["returncode"] == 0:
            self.repeated_timeout = False
            self._save_state(state)
            self.scripts.append(code)
            self._failed_steps.clear()
            self.last_failure = ""
            self.rejected_retries = 0
            if self.requested_suffix is not None:
                await self._checkpoint_office()
        else:
            output["diagnostic"] = analysis_diagnostic(result["returncode"], result["text"])
            self.last_failure = output["diagnostic"]
            self._failed_steps[signature] = self.last_failure
        return output

    def delivery_candidates(self):
        if self.requested_suffix is None or self.files_truncated or len(self.workspace_files) >= 60:
            return []
        return [name for name in self.office_files if name.lower().endswith(self.requested_suffix or OFFICE_SUFFIXES)
                and not re.search(
                    r"(?:^|/)[.~]|(?:^|[/._ -])(?:scratch|temp|tmp|draft|test|sample|intermediate)(?:[/._ -]|$)|草稿|临时",
                    name, re.IGNORECASE,
                )]

    async def _checkpoint_office(self):
        # One bounded, turn-local copy survives a later step timing out. It is not a chat attachment.
        previous, self.checkpoint = self.checkpoint, None
        unchanged, self.unchanged_checkpoint_steps = self.unchanged_checkpoint_steps, 0
        names = self.delivery_candidates()
        if len(names) != 1 or sum(name.lower().endswith(self.requested_suffix or OFFICE_SUFFIXES)
                                  for name in self.office_files) != 1:
            return
        with suppress(ValueError):
            name = safe_output_path(names[0])
            _, data = await self._call("output", filename=name)
            self.checkpoint = (name, data)
            if previous == self.checkpoint:
                self.unchanged_checkpoint_steps = unchanged + 1

    async def sheet_preview(self, data):
        return await self._office_preview(data, ".xlsx")

    async def _office_preview(self, data, suffix):
        """Render a copy in the current worker or a temporary render-only job."""
        if not self.path:
            return None
        key = self.job or uuid4().hex
        temporary = self.job is None
        try:
            if not temporary:
                _, preview = await self._call("render", suffix=suffix, payload=data)
                return preview
            await request(self.path, "start", job=key, actor=self.actor.id)
            _, preview = await request(self.path, "render", job=key, suffix=suffix, payload=data)
            return preview
        except ValueError:
            # Rendering is optional. Structural validation and blocking findings still apply.
            return None
        finally:
            if temporary:
                with suppress(ValueError):
                    await request(self.path, "close", job=key, timeout=15)

    async def deliver_checkpoint(self, evidence, *, check, require_formula_links):
        """Run normal publication checks on exactly the bytes from the last successful step."""
        if not self.checkpoint:
            raise ValueError("No completed Office file is available")
        name, _ = self.checkpoint
        # publish() rechecks the content digest. A changed or unseen file returns a fresh review.
        args = {"filenames": [name], "action": "publish", "review_id": self.output_review_id}
        options = {"check": check, "require_formula_links": require_formula_links, "review_office": True,
                   "from_checkpoint": True}
        review = await self.publish(args, evidence, **options)
        if review.get("files"):
            return review["files"], bool(self.output_previews.get(name))
        if self.output_review_blocked:
            raise ValueError("The Office file has blocking review findings")
        result = await self.publish({**args, "action": "publish", "review_id": review["review_id"]},
                                    evidence, **options)
        return result["files"], bool(self.output_previews.get(name))

    def _record_preview(self, name, details, start):
        """Track ranges supplied to the model, without assuming visual approval."""
        progress = {}
        if "worksheet_count" in details:
            views = [("sheets", details["worksheet_count"], range(start, start + len(details["sheets"])))]
            if printed := details.get("print_preview"):
                views.append(("print_pages", printed["page_count"], [p["page"] for p in printed["pages"]]))
        else:
            views = [("pages", details.get("page_count"), [p["page"] for p in details.get("pages", [])])]
        for kind, total, numbers in views:
            if not numbers or not total:
                continue
            seen = self.preview_pages.setdefault((name, kind), set())
            seen.update(numbers)
            progress[kind] = {
                "first": numbers[0], "last": numbers[-1], "total": total,
                "next_unseen": next((i for i in range(1, total + 1) if i not in seen), None),
            }
        return progress

    def resolve_output(self, value):
        path = safe_output_path(value)
        if "/" in value or path in self.workspace_files or self.files_truncated:
            return path
        matches = [name for name in self.workspace_files if name.endswith("/" + path)]
        if len(matches) > 1:
            raise ValueError("Output filename is ambiguous. Choose its complete path relative to /work.")
        return safe_output_path(matches[0]) if matches else path

    async def publish(self, args, evidence, *, check=None, require_formula_links=False, review_office=False,
                      visual=False, from_checkpoint=False):
        from src.analysis_workspace.artifacts import validate_delivery

        job = self.job or self.lost_job
        if not job or (not self.job and not from_checkpoint):
            raise ValueError("Run Python before publishing results")
        resolve = safe_output_path if from_checkpoint else self.resolve_output
        filenames = list(dict.fromkeys(resolve(name) for name in self._ids(args.get("filenames", []), 6, 226)))
        if len({Path(name).name.casefold() for name in filenames}) != len(filenames):
            raise ValueError("Choose distinct output filenames before publishing together.")
        if not filenames:
            raise ValueError("Choose at least one generated file")
        self.sources.include(evidence.sources.metadata())
        self.check()
        if check:
            check()
        files = []
        total = 0
        for filename in filenames:
            if from_checkpoint:
                if not self.checkpoint or filename != self.checkpoint[0]:
                    raise ValueError("The selected file is unavailable")
                raw = self.checkpoint[1]
            else:
                _, raw = await self._call("output", filename=filename)
            data = await asyncio.to_thread(validate_delivery, filename, raw, require_formula_links=require_formula_links)
            total += len(data)
            if total > 100 * 1024**2:
                raise ValueError("Selected results exceed the publication limit")
            files.append((filename, data))
        documents = [(name, data) for name, data in files
                     if Path(name).suffix.lower() in {".xlsx", ".docx", ".pptx", ".pdf"}]
        if review_office and documents:
            signature = sha256(json.dumps(
                [(name, sha256(data).hexdigest()) for name, data in files], ensure_ascii=False,
            ).encode()).hexdigest()
            if args.get("action") in ("review", "inspect") or args.get("review_id") != signature or self.output_review_id != signature:
                from src.chat_outputs.review import review_artifact

                reviews, images = [], []
                start = args.get("start_page", 1)
                print_page = args.get("print_page", 1)
                target = resolve(args["inspect_filename"]) if "inspect_filename" in args else documents[0][0]
                if type(start) is not int or start < 1 or target not in [name for name, _ in documents]:
                    raise ValueError("Select an Office filename and positive start_page")
                if type(print_page) is not int or print_page < 1:
                    raise ValueError("Choose a positive print page number")
                cursor = (target, start, print_page, visual)
                if (signature == self.output_review_id and not self.preview_remaining and not self.output_review_blocked
                        and cursor in self.preview_ranges):
                    return {"status": "review_required", "review_id": signature, "review": [],
                            "duplicate_preview": True, "next_action": "publish"}
                previews_by_file = {}
                for name, data in documents:
                    suffix = Path(name).suffix.lower()
                    preview = self.output_previews.get(name) if self.output_review_id == signature else None
                    if not preview and suffix in {".docx", ".pptx", ".xlsx"}:
                        preview = await self._office_preview(data, suffix)
                        self.check()
                    if preview:
                        previews_by_file[name] = preview
                    details, previews = await asyncio.to_thread(
                        review_artifact, name, data, preview, visual=visual and name == target, render_document=False,
                        start=start if name == target else 1,
                        print_page=print_page if name == target else 1,
                    )
                    reviews.append({"filename": name, **details})
                    images.extend(previews)
                self.check()
                if check:
                    check()
                if self.output_review_id != signature:
                    self.preview_ranges.clear()
                    self.preview_pages.clear()
                    self.preview_remaining = {name for name, _ in documents}
                self.preview_ranges.add(cursor)
                for review in reviews:
                    name = review["filename"]
                    if name == target:
                        progress = self._record_preview(name, review, start)
                        review["progress"] = progress
                        if all(p["next_unseen"] is None for p in progress.values()):
                            self.preview_remaining.discard(name)
                self.output_previews = previews_by_file
                self.output_review_id = signature
                self.output_review_blocked = any(details.get("blocking") for details in reviews)
                next_action = "inspect" if self.preview_remaining else "publish"
                return {"status": "review_required", "review_id": signature, "review": reviews,
                        "remaining_files": sorted(self.preview_remaining),
                        "next_action": "revise" if self.output_review_blocked else next_action,
                        "_preview_images": images}
            if self.output_review_blocked:
                raise ValueError("Correct the blocking review findings and review the revised file before publishing")
        source = self.sources.metadata()
        provenance = {"analysis_id": job, "runtime_image": self.image,
                      "input_files": self.inputs, "evidence_files": list(self.evidence_files.values())}

        def authorize():
            self.check()
            if check:
                check()

        def save(name, data, info):
            digest = sha256(data).hexdigest()
            return publish_output(self.sessions, self.sid, Path(name).name, data,
                                  operation=f"analysis:{job}:{name}:{digest}", source=source,
                                  provenance=info, check=authorize,
                                  preview_data=self.output_previews.get(name) if review_office and documents and
                                  self.output_review_id == signature else None)

        if self.evidence_payloads:
            manifest = {name: json.loads(data) for name, data in self.evidence_payloads.items()}
            saved_evidence = await asyncio.to_thread(
                save, "analysis-evidence.json", json.dumps(manifest, ensure_ascii=False).encode(),
                {**provenance, "internal": True},
            )
            provenance["evidence_attachment_id"] = saved_evidence["id"]
        if self.scripts:
            # Keep each successful step separate when compiling the replay.
            script = "\n".join(
                f"exec(compile({code!r}, 'step-{index}.py', 'exec'))"
                for index, code in enumerate(self.scripts, 1)
            )
            saved_script = await asyncio.to_thread(
                save, "analysis.py", (script + "\n").encode(), {**provenance, "internal": True},
            )
            provenance["script_attachment_id"] = saved_script["id"]
        written = []
        for name, data in files:
            try:
                written.append(await asyncio.to_thread(save, name, data, provenance))
            except (PermissionError, OSError, ValueError) as exc:
                if not written:
                    raise
                return {"files": written, "error": str(exc)}
        return {"files": written}
