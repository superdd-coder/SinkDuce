"""Publish generated files through conversation attachment storage and ACLs."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import fcntl
import json
import re

from src.chat_attachments.models import MAX_FILE_BYTES
from src.chat_attachments.store import for_sessions
from src.chatbox.history_access import ChatSources


_FINANCIAL_MODEL = re.compile(r"\bfinancial[\s-]*model(?:ing|ling|s)?\b|财务模型|财务建模|财模", re.I)
_BUILD_MODEL = re.compile(
    r"\b(?:build|create|generate|make|prepare|produce|construct|develop|export|deliver)\b|制作|生成|构建|建立|搭建|做|进行|导出|交付",
    re.I,
)
_OTHER_FORMAT = r"(?:csv|tsv|json|pdf|docx|pptx|word|powerpoint|google sheets)"
_EXPLICIT_OUTPUT = re.compile(
    rf"\b(?:as|into|export\s+(?:to|as)|output\s+(?:to|as)|deliver\s+as)\s+(?:an?\s+)?\.?{_OTHER_FORMAT}\b"
    rf"|(?:用|以|导出为|输出为|生成为|另存为)\s*\.?{_OTHER_FORMAT}\b"
    rf"|\b{_OTHER_FORMAT}\s*(?:格式|文件|format|output)\b",
    re.I,
)


_RETRY_MODEL = re.compile(
    r"重[跑做算试]|再[跑做算试]|继续|去做|再来|补(?:一下|上|做|文件)|\b(?:try again|run again|retry|continue)\b", re.I,
)


_WORKBOOK = re.compile(r"\b(?:xlsx|excel\s+(?:file|workbook)|workbook)\b|Excel\s*(?:文件|工作簿)|工作簿", re.I)


def is_workbook_retry(message: str) -> bool:
    return bool(_RETRY_MODEL.search(message) and not _EXPLICIT_OUTPUT.search(message))


def requests_financial_workbook(message: str, earlier: list[str] | None = None) -> bool:
    if _EXPLICIT_OUTPUT.search(message):
        return False
    if _BUILD_MODEL.search(message) and (_FINANCIAL_MODEL.search(message) or _WORKBOOK.search(message)):
        return True
    if is_workbook_retry(message):
        for previous in reversed(earlier or []):
            if _EXPLICIT_OUTPUT.search(previous):
                return False
            if requests_financial_workbook(previous):
                return True
    return False


def requires_model_formulas(message: str, earlier: list[str] | None = None) -> bool:
    if _EXPLICIT_OUTPUT.search(message):
        return False
    if _FINANCIAL_MODEL.search(message) and _BUILD_MODEL.search(message):
        return True
    if is_workbook_retry(message):
        for previous in reversed(earlier or []):
            if _EXPLICIT_OUTPUT.search(previous):
                return False
            if requires_model_formulas(previous):
                return True
            if requests_financial_workbook(previous):
                return False
    return False


def reference(file):
    return {"id": file.id, "session_id": file.session_id, "filename": file.filename,
            "size": file.size, "created_at": file.created_at}


def output_sources(file):
    if not file.generated:
        return
    source = ChatSources()
    source.include(file.generated.get("source") or {})
    source.require_current()


@contextmanager
def _publication_lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".output-publication.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish_output(sessions, sid, filename, data, *, operation, source, provenance=None, check=None, preview_data=None):
    origin = sessions.get_session(sid)
    if origin is None:
        raise FileNotFoundError("Conversation is unavailable")
    store = for_sessions(sessions)
    filename = store.validate_filename(filename)
    if not 1 <= len(data) <= MAX_FILE_BYTES:
        raise ValueError("Generated file is empty or exceeds 50 MiB")
    operation_id = sha256(operation.encode("utf-8")).hexdigest()
    identity = (origin.created_at, origin.created_by)

    def downloadable(file):
        if not file or file.status != "ready" or file.size != len(data):
            return False
        try:
            path = store.source_path(sid, file.id)
            return path.is_file() and path.stat().st_size == file.size
        except FileNotFoundError:
            return False

    def verify():
        latest = sessions.get_session(sid)
        if latest is None or (latest.created_at, latest.created_by) != identity:
            raise FileNotFoundError("Conversation was removed while generating the file")
        guard = ChatSources()
        guard.include(source)
        guard.require_current()
        if check:
            check()

    with _publication_lock(store.root):
        verify()
        for previous in store.list(sid):
            if previous.generated and previous.generated.get("operation") == operation_id:
                output_sources(previous)
                if downloadable(previous):
                    return reference(previous)
        lease = store.resources.reserve(sid, origin.created_by or "local",
                                        len(data) + len(preview_data or b""), parse=False, check=verify)
        try:
            store.upload_path(lease).write_bytes(data)
            file = store.commit_upload(lease, filename, len(data), generated={
                "operation": operation_id, "source": source, "provenance": provenance or {},
            }, check=verify, preview_data=preview_data)
            if not downloadable(store.get(sid, file.id)):
                raise ValueError("The generated file could not be read back from conversation storage")
        finally:
            store.resources.abort(lease)
    return reference(file)


@dataclass(frozen=True)
class OfficeArtifact:
    filename: str
    data: bytes
    operation: str
    source: dict
    provenance: dict
    preview_data: bytes | None = None

    formula_issue: str = ""

    def publish(self, sessions, sid, *, check=None):
        if self.formula_issue:
            raise ValueError(self.formula_issue)
        return publish_output(sessions, sid, self.filename, self.data, operation=self.operation,
                              source=self.source, provenance=self.provenance, check=check,
                              preview_data=self.preview_data)


def prepare_office_output(reports, sid, args, evidence, *, require_formula_links=False):
    from src.chat_outputs.office import presentation_preview, render_presentation, render_workbook

    preview_data = None
    formula_issue = ""
    fmt = args.get("format")
    title = str(args.get("title") or "Document").strip()[:130] or "Document"
    provenance = {}
    if fmt in {"docx", "pdf"}:
        from src.reports.assets import SourceImages
        from src.reports.rendering import render_docx, render_pdf

        rid, revision = args.get("report_id"), args.get("revision")
        if not isinstance(rid, str) or type(revision) is not int or revision < 1:
            raise ValueError("Use the report ID and exact revision from the Writer tools")
        report = reports.read(sid, rid, revision)
        provenance = {"report_id": rid, "revision": revision, "format": fmt}
        title = report["title"][:130]
        evidence.sources.include(report.get("_source_access"))
        evidence.sources.require_current()
        renderer = render_docx if fmt == "docx" else render_pdf
        if reports.export_state(sid, rid, revision, fmt)["status"] == "ready":
            data = reports.export_path(sid, rid, revision, fmt).read_bytes()
        else:
            data = renderer(report, source_images=SourceImages(sid, reports.root.parent / "chat_attachments"))
    elif fmt == "pptx":
        from src.reports.rendering import location_label

        citations = {row["id"]: " · ".join(filter(None, (row.get("title") or row["id"], location_label(row))))
                     for row in evidence.records()}
        slides = args.get("slides")
        if not isinstance(slides, list):
            raise ValueError("Provide slides with editable layout and content")
        def resolve_image(ref):
            from src.reports.assets import SourceImages

            record = next((item for item in evidence.records() if item["id"] == ref), None)
            if not record or record["kind"] != "image" or reports is None:
                return None
            evidence.sources.include(record["source"])
            evidence.sources.require_current()
            return SourceImages(sid, reports.root.parent / "chat_attachments")(record, {})

        indices = []
        data = render_presentation(title, slides, sources=citations, slide_indices=indices, resolve_image=resolve_image)
        preview_data = presentation_preview(data, slides)
        provenance = {"format": fmt, "slide_indices": indices, "preview": "verified" if preview_data else "unavailable"}
    elif fmt == "xlsx":
        from src.analysis_workspace.artifacts import MissingFormulaLinks, validate_delivery

        sheets = args.get("sheets")
        if not isinstance(sheets, list):
            raise ValueError("Provide sheets with rows and optional charts")
        data = render_workbook(sheets)
        try:
            validate_delivery("workbook.xlsx", data, require_formula_links=require_formula_links)
        except MissingFormulaLinks as exc:
            formula_issue = str(exc)
    else:
        raise ValueError("Choose docx, pdf, pptx or xlsx")
    filename = store_title(title) + "." + fmt
    spec = provenance if fmt in {"docx", "pdf"} else {**args, "sources": evidence.sources.metadata()}
    if fmt in {"xlsx", "pptx"}:
        spec = {**spec, "office_layout": 4}
    operation = json.dumps(spec, sort_keys=True, ensure_ascii=False)
    return OfficeArtifact(filename, data, f"office:{operation}", evidence.sources.metadata(), provenance, preview_data, formula_issue)


def require_same_conversation(sessions, sid, origin):
    current = sessions.get_session(sid)
    if current is None or origin is None or (current.created_at, current.created_by) != (origin.created_at, origin.created_by):
        raise FileNotFoundError("Conversation is unavailable")


def build_office_output(sessions, reports, sid, args, evidence, *, check=None, require_formula_links=False):
    origin = sessions.get_session(sid)
    require_same_conversation(sessions, sid, origin)

    def verify():
        require_same_conversation(sessions, sid, origin)
        if check:
            check()

    artifact = prepare_office_output(reports, sid, args, evidence, require_formula_links=require_formula_links)
    return artifact.publish(sessions, sid, check=verify)


def store_title(title):
    return re.sub(r'[\\/\x00-\x1f]', "_", title).strip(". ") or "Document"


def merge_file_changes(existing, incoming):
    seen = {file["id"] for file in existing}
    for file in incoming:
        if file["id"] not in seen:
            existing.append(file)
            seen.add(file["id"])
