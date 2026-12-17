"""Review the rendered artifact, then publish exactly the reviewed version."""

import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.chat_attachments.models import MAX_FILE_BYTES
from src.chat_outputs.service import OfficeArtifact, prepare_office_output, require_same_conversation
from src.chatbox.history_access import ChatSources

_MAX_DRAFTS = 6
_MAX_PREVIEW_PAGES = 4
_MAX_PREVIEW_TEXT = 350
_REPEATED_HEADING = re.compile(r"\s+")


def _short(value, limit=120):
    return str(value)[:limit] if value is not None else None


def _color(color, fallback):
    return f"#{color.rgb[-6:]}" if color is not None and color.type == "rgb" else fallback


def _sheet_image(sheet, rows, widths):
    from PIL import Image, ImageDraw, ImageFont

    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if not font_path.is_file():
        font_path = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    font = ImageFont.truetype(str(font_path), 13) if font_path.is_file() else ImageFont.load_default()
    pixels = [round(max(48, min(220, width * 7))) for width in widths]
    image = Image.new("RGB", (sum(pixels) + 4, len(rows) * 25 + 32), "white")
    draw = ImageDraw.Draw(image)
    draw.text((8, 5), sheet.title, fill="#182B24", font=font)
    for y, row in enumerate(rows, 1):
        x = 2
        for cell, width in zip(row, pixels):
            top = y * 25
            background = _color(cell.fill.fgColor, "#FFFFFF") if cell.fill.patternType == "solid" else "#FFFFFF"
            draw.rectangle((x, top, x + width, top + 24), fill=background, outline="#DDE5E0")
            value = cell.value
            if cell.data_type == "f":
                value = "fx " + str(value)[1:]
            elif isinstance(value, (int, float)) and not isinstance(value, bool) and cell.number_format in {"0.0%", "0.00%"}:
                value = f"{value:.1%}"
            text = (_short(value) or "").splitlines()
            text = text[0] if text else ""
            if draw.textlength(text, font=font) > width - 12:
                while text and draw.textlength(text + "…", font=font) > width - 12:
                    text = text[:-1]
                text += "…"
            text_width = draw.textlength(text, font=font)
            left = x + 6
            if cell.alignment.horizontal == "right":
                left = x + width - 6 - text_width
            elif cell.alignment.horizontal == "center":
                left = x + (width - text_width) / 2
            draw.text((left, top + 5), text, fill=_color(cell.font.color, "#182B24"), font=font)
            x += width
    stream = BytesIO()
    image.save(stream, "JPEG", quality=82)
    return stream.getvalue()


def _formula_issues(book):
    from openpyxl.formula.tokenizer import Tokenizer

    names = {sheet.title.casefold() for sheet in book.worksheets}
    issues = []
    for i, sheet in enumerate(book.worksheets, 1):
        # Sparse sheets can have a very large bounding box.
        for cell in sheet._cells.values():
            if cell.data_type != "f" or not isinstance(cell.value, str):
                continue
            for token in Tokenizer(cell.value).items:
                if token.subtype != "RANGE":
                    continue
                tab, _, address = token.value.rpartition("!")
                tab = tab.strip("'").replace("''", "'").casefold() if tab else sheet.title.casefold()
                if tab not in names:
                    issues.append(f"Sheet {i}, {cell.coordinate}: formula references a missing worksheet.")
                elif tab == sheet.title.casefold() and address.replace("$", "").upper() == cell.coordinate:
                    issues.append(f"Sheet {i}, {cell.coordinate}: formula references itself.")
                if len(issues) >= 20:
                    return issues
    return issues


def workbook_review(data: bytes, *, start=1, visual=False, preview=None, print_page=1):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import get_column_letter

    book = load_workbook(BytesIO(data), read_only=False, keep_links=False)
    sheets, findings, images = [], [], []
    try:
        blocking = _formula_issues(book)
        if not 1 <= start <= len(book.worksheets):
            raise ValueError("Choose a worksheet within the workbook")
        for sheet in book.worksheets[start - 1 : start + 2]:
            rows = list(sheet.iter_rows(max_row=min(max(sheet.max_row, 1), 7),
                                        max_col=min(max(sheet.max_column, 1), 8)))
            letters = [get_column_letter(index) for index in range(1, len(rows[0]) + 1)]
            widths = [sheet.column_dimensions[letter].width if letter in sheet.column_dimensions else 13
                      for letter in letters]
            sample = [{"row": index, "cells": [_short(cell.value, 80) for cell in row]}
                      for index, row in enumerate(rows, 1)]
            if not any(value for value in sample[0]["cells"]):
                findings.append(f"{sheet.title}: the first row has no visible labels.")
            populated = [cell for row in rows for cell in row if cell.value is not None]
            if len(populated) >= 4 and not any(cell.has_style for cell in populated):
                findings.append(f"Sheet {len(sheets) + start} uses default styling throughout. Format headers, units and key figures.")
            if any(cell.data_type == "s" and str(cell.value).startswith("=") for cell in populated):
                findings.append(f"Sheet {len(sheets) + start} has text beginning with =. Check intended calculations in the formulas map.")
            sheets.append({
                "name": sheet.title, "rows": sheet.max_row, "columns": sheet.max_column,
                "chart_count": len(sheet._charts), "freeze_panes": sheet.freeze_panes, "sample": sample,
                "column_widths": widths,
                "number_formats": sorted({cell.number_format for row in rows for cell in row
                                          if cell.data_type in {"n", "f"} and cell.value is not None})[:8],
            })
            if visual and not preview:
                images.append(_sheet_image(sheet, rows, widths))
        result = {"view": "workbook_readback", "worksheet_count": len(book.worksheets),
                  "sheets": sheets, "findings": findings, "blocking": blocking,
                  "next_start_page": start + 3 if start + 3 <= len(book.worksheets) else None}
        if preview:
            printed, images = _page_review(preview, print_page, visual=visual, spreadsheet=True)
            result["print_preview"] = printed
            blocking.extend(printed["blocking"])
        else:
            result["calculation"] = "Readback only. Calculated results and print layout were not verified."
        return result, images
    finally:
        book.close()


def _pdf_preview(data: bytes, suffix: str) -> bytes | None:
    from subprocess import TimeoutExpired

    from src.chat_attachments.rendering import office_binary, office_pdf
    from src.meeting.exports import ExportBusy, conversion_slot

    if not office_binary():
        return None
    try:
        with conversion_slot(), TemporaryDirectory(prefix="sinkduce-office-review-") as directory:
            source = Path(directory) / f"artifact{suffix}"
            source.write_bytes(data)
            preview = office_pdf(source)
            if preview and preview.stat().st_size <= 10 * 1024**2:
                return preview.read_bytes()
    except (ExportBusy, OSError, TimeoutExpired, ValueError):
        pass
    return None


def _page_review(data: bytes, start: int, *, visual: bool, spreadsheet=False):
    import pdfplumber

    with pdfplumber.open(BytesIO(data)) as pdf:
        count = len(pdf.pages)
        if not 1 <= start <= count:
            raise ValueError("Choose a page within the rendered file")
        indices = list(range(start - 1, min(count, start - 1 + _MAX_PREVIEW_PAGES)))
        pages = []
        findings, blocking = [], []
        for i, page in enumerate(pdf.pages):
            text = (page.extract_text() or "").strip()
            if i in indices:
                pages.append({"page": i + 1, "text": _short(text, _MAX_PREVIEW_TEXT)})
            if spreadsheet:
                errors = re.findall(r"#(?:DIV/0!|VALUE!|REF!|NAME\?|NUM!|NULL!)|Err:[ ]*\d{3}", text)
                if errors:
                    blocking.append(f"Print page {i + 1}: check calculation errors {', '.join(sorted(set(errors)))}.")
                if "###" in text:
                    findings.append(f"Print page {i + 1}: widen columns showing overflow marks.")
            if not text and not page.images:
                findings.append(f"Page {i + 1} appears blank.")
            if any(c["x0"] < -2 or c["top"] < -2 or c["x1"] > page.width + 2 or
                   c["bottom"] > page.height + 2 for c in page.chars):
                blocking.append(f"Page {i + 1} has text beyond the page boundary.")
        result = {"view": "rendered_pages", "page_count": count, "pages": pages,
                  "findings": findings[:20], "blocking": blocking[:20],
                  "next_start_page": indices[-1] + 2 if indices[-1] + 1 < count else None}
    images = []
    if visual:
        import pypdfium2
        from src.parsers.pdf import _PDFIUM_RENDER_LOCK

        with _PDFIUM_RENDER_LOCK, pypdfium2.PdfDocument(data) as pdf:
            for i in indices:
                page = pdf[i]
                bitmap = page.render(scale=min(1.25, 1050 / max(page.get_size())))
                image = BytesIO()
                bitmap.to_pil().convert("RGB").save(image, "JPEG", quality=78)
                images.append(image.getvalue())
                bitmap.close()
                page.close()
    return result, images


def review_artifact(filename, data, preview=None, *, start=1, visual=False, render_document=True, print_page=1):
    if type(print_page) is not int or print_page < 1:
        raise ValueError("Choose a positive print page number")
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        return workbook_review(data, start=start, visual=visual, preview=preview, print_page=print_page)
    if suffix == ".pdf":
        preview = data
    elif not preview and render_document:
        preview = _pdf_preview(data, suffix)
    if preview:
        return _page_review(preview, start, visual=visual)

    findings = []
    if suffix == ".pptx":
        from pptx import Presentation

        deck = Presentation(BytesIO(data))
        pages = [[shape.text for shape in slide.shapes if shape.has_text_frame and shape.text]
                 for slide in deck.slides]
        titles = [_REPEATED_HEADING.sub(" ", page[0].casefold()).strip() for page in pages if page]
        if len(set(titles)) < len(titles):
            findings.append("Some slides repeat the same heading. Check that each slide has a distinct takeaway.")
    elif suffix == ".docx":
        from docx import Document

        doc = Document(BytesIO(data))
        pages = [[p.text for p in doc.paragraphs if p.text]]
    else:
        raise ValueError("Choose a supported Office file to review")
    if not 1 <= start <= len(pages):
        raise ValueError("Choose a valid preview page")
    return {"view": "document_readback", "page_count": len(pages) if suffix == ".pptx" else None,
            "pages": [{"page": i + 1, "text": _short("\n".join(parts), _MAX_PREVIEW_TEXT)}
                      for i, parts in enumerate(pages) if start - 1 <= i < start - 1 + _MAX_PREVIEW_PAGES],
            "next_start_page": start + _MAX_PREVIEW_PAGES if start + _MAX_PREVIEW_PAGES <= len(pages) else None,
            "findings": findings}, []


@dataclass
class Draft:
    spec: dict
    artifact: OfficeArtifact | None
    source: dict
    blocked: bool = False
    published: dict | None = None


class OfficeReview:
    """Private, turn-scoped drafts with optimistic revision IDs."""

    def __init__(self, sessions, reports, sid, evidence, *, formula_links=False, workspace=None):
        self.workspace = workspace
        self.sessions, self.reports, self.sid, self.evidence = sessions, reports, sid, evidence
        self.formula_links = formula_links
        self.origin = sessions.get_session(sid)
        self.drafts: dict[str, Draft] = {}

    def pending(self) -> bool:
        return any(draft.published is None for draft in self.drafts.values())

    def execute(self, args, *, check=None, visual=False):
        if not isinstance(args, dict):
            raise ValueError("Provide structured Office arguments")
        def verify():
            require_same_conversation(self.sessions, self.sid, self.origin)
            if check:
                check()

        verify()
        action = args.get("action", "draft")
        selected = args.get("draft_id")
        draft = None
        if action in {"revise", "inspect", "publish", "discard"}:
            draft = self.drafts.get(selected) if isinstance(selected, str) else None
            if draft is None:
                raise ValueError("Use the latest reviewed draft ID from this turn")
            guard = ChatSources()
            guard.include(draft.source)
            guard.require_current()
        if action == "discard":
            if draft.published is not None:
                raise ValueError("Only unpublished drafts can be discarded")
            del self.drafts[selected]
            return {"status": "discarded"}, []
        if draft and draft.artifact is None and action != "revise":
            raise ValueError("This draft needs revision before it can be inspected or published")
        if action == "publish":
            if draft.artifact.formula_issue:
                raise ValueError(draft.artifact.formula_issue)
            if draft.blocked:
                raise ValueError("Correct the blocking review findings and review the new draft before publishing")
            draft.published = draft.artifact.publish(self.sessions, self.sid, check=verify)
            return {"files": [draft.published]}, []
        start = args.get("start_page", 1)
        if type(start) is not int or start < 1:
            raise ValueError("Use a positive preview page number")
        if action == "inspect":
            return self._inspect(selected, draft.artifact, start, visual, args.get("print_page", 1))
        if action not in {"draft", "revise"}:
            raise ValueError("Choose draft, inspect, revise, publish or discard")
        if draft and draft.published is not None:
            raise ValueError("Start a new draft to revise an already published file")
        if action == "draft":
            # Some models resubmit a corrected full specification instead of
            # an edit. Replace only the unrenderable attempt of the same type.
            for key, previous in self.drafts.items():
                if previous.artifact is None and previous.spec.get("format") == args.get("format"):
                    guard = ChatSources()
                    guard.include(previous.source)
                    guard.require_current()
                    selected, draft = key, previous
                    break
        if not draft and len(self.drafts) >= _MAX_DRAFTS:
            raise ValueError("Revise or publish an existing Office draft before starting another")
        keys = {"format", "title", "sheets", "slides", "report_id", "revision"}
        spec = {key: value for key, value in args.items() if key in keys}
        if action == "revise":
            spec = {**draft.spec, **spec, "format": draft.spec["format"]}
            edits = args.get("edits", [])
            group = {"xlsx": "sheets", "pptx": "slides"}.get(spec["format"])
            if edits:
                if not group or not isinstance(edits, list) or not isinstance(spec.get(group), list):
                    raise ValueError("Revise Word or PDF by supplying the new Writer report revision")
                parts = list(spec[group])
                for edit in edits:
                    index = edit.get("index") if isinstance(edit, dict) else None
                    content = edit.get("content") if isinstance(edit, dict) else None
                    if type(index) is not int or not 1 <= index <= len(parts) or not isinstance(content, dict):
                        raise ValueError("Each edit needs a valid one-based sheet or slide index and replacement content")
                    parts[index - 1] = content
                spec[group] = parts
        try:
            artifact = prepare_office_output(self.reports, self.sid, spec, self.evidence,
                                             require_formula_links=self.formula_links)
        except ValueError as exc:
            if spec.get("format") not in ("xlsx", "pptx"):
                raise
            # Keep invalid specifications private and editable. Never publish
            # an artifact from a previous revision under the failed revision ID.
            verify()
            source = ChatSources()
            source.include(self.evidence.sources.metadata())
            if draft:
                source.include(draft.source)
            source.require_current()
            draft_id = uuid4().hex
            if draft:
                del self.drafts[selected]
            self.drafts[draft_id] = Draft(spec, None, source.metadata(), blocked=True)
            return {"status": "revision_required", "draft_id": draft_id, "error": str(exc),
                    "repair": "Use action=revise with this draft_id and edits containing the one-based index and replacement content."}, []
        if len(artifact.data) + sum(len(d.artifact.data) for key, d in self.drafts.items()
                                    if key != selected and d.artifact is not None) > MAX_FILE_BYTES:
            raise ValueError("Office drafts exceed the review size limit")
        if draft:
            source = ChatSources()
            source.include([draft.source, artifact.source])
            source.require_current()
            artifact = replace(artifact, source=source.metadata())
        if spec.get("format") == "xlsx":
            from src.analysis_workspace.service import AnalysisTurn
            worker = self.workspace or AnalysisTurn(self.sessions, self.sid)
            if worker.path:
                # The chat loop calls execute in a worker thread.
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    artifact = replace(artifact, preview_data=asyncio.run(worker.sheet_preview(artifact.data)))
        if not artifact.preview_data and Path(artifact.filename).suffix.lower() == ".docx":
            artifact = replace(artifact, preview_data=_pdf_preview(artifact.data, ".docx"))
        artifact = replace(artifact, operation=f"{artifact.operation}:reviewed:{sha256(artifact.data).hexdigest()}")
        draft_id = uuid4().hex
        # After a partial edit show the changed page rather than the cover.
        if action == "revise" and edits and "start_page" not in args:
            first = min(edit["index"] for edit in edits)
            indices = artifact.provenance.get("slide_indices", [])
            start = indices.index(first) + 1 if first in indices else first
        result = self._inspect(draft_id, artifact, start, visual, args.get("print_page", 1))
        verify()
        if draft:
            del self.drafts[selected]
        blocked = bool(result[0]["review"].get("blocking"))
        self.drafts[draft_id] = Draft(spec, artifact, artifact.source, blocked=blocked)
        return result

    @staticmethod
    def _inspect(draft_id, artifact, start, visual, print_page=1):
        details, images = review_artifact(artifact.filename, artifact.data, artifact.preview_data, start=start, visual=visual, print_page=print_page)
        if "slide_indices" in artifact.provenance:
            details["slide_indices"] = artifact.provenance["slide_indices"]
        if artifact.formula_issue:
            details["blocking"] = [artifact.formula_issue, *details.get("blocking", [])]
            details["findings"].insert(0, artifact.formula_issue)
        return {"status": "review_required", "draft_id": draft_id,
                "filename": artifact.filename, "review": details}, images
