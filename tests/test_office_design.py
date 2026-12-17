import base64
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.chat_attachments.store import for_sessions
from src.chat_outputs.office import render_presentation, render_workbook
from src.chat_outputs.review import OfficeReview, review_artifact
from src.chatbox.citations import EvidenceRegistry
from src.db.sessions import SessionStore
from src.reports.store import for_sessions as reports_for


def test_canvas_from_managed_image_requires_review_of_corrected_version(tmp_path):
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    stream = BytesIO()
    Image.new("RGB", (100, 50), "#448877").save(stream, "PNG")
    store = for_sessions(sessions)
    item = store.create(sid, "swatch.png", stream.getvalue())
    store.finish(sid, item.id, content="", position_map=[], parser="local",
                 images=[{"url": "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()}])
    store.bind(sid, [item.id])
    evidence = EvidenceRegistry(sid)
    ref = evidence.register("", {"attachment_id": item.id, "image_index": 0}, kind="image")["id"]
    review = OfficeReview(sessions, reports_for(sessions), sid, evidence)
    blocks = [
        {"kind": "panel", "box": [0, 0, 40, 100], "color": "#113355"},
        {"kind": "text", "box": [3, 10, 33, 25], "text": "24 samples", "color": "FFFFFF", "size": 26},
        {"kind": "image", "box": [30, 0, 50, 90], "evidence_id": ref},
    ]
    spec = {"layout": "canvas", "title": "Palette", "blocks": blocks}
    failed, _ = review.execute({"format": "pptx", "slides": [spec]})
    assert failed["status"] == "revision_required" and "overlap" in failed["error"]
    fixed = [*blocks[:2], {**blocks[2], "box": [45, 0, 55, 100]}]
    result, images = review.execute({"action": "revise", "draft_id": failed["draft_id"],
                                     "edits": [{"index": 1, "content": {**spec, "blocks": fixed}}]}, visual=True)
    assert result["status"] == "review_required"
    if result["review"]["view"] == "rendered_pages":
        assert images
    with pytest.raises(ValueError):
        review.execute({"action": "publish", "draft_id": failed["draft_id"]})
    published, _ = review.execute({"action": "publish", "draft_id": result["draft_id"]})
    with store.source_path(sid, published["files"][0]["id"]).open("rb") as source:
        page = Presentation(source).slides[0]
    pic = next(s for s in page.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
    assert pic.width / pic.height == pytest.approx(2)
    assert any(s.has_text_frame and s.text == "24 samples" for s in page.shapes)
    assert ref in page.notes_slide.notes_text_frame.text


def test_canvas_rejects_missing_evidence_and_out_of_bounds():
    for box in ([1, 1, 99, 70], [90, 0, 50, 20]):
        with pytest.raises(ValueError, match="Slide 1"):
            render_presentation("Draft", [{"layout": "canvas", "title": "Result", "blocks": [
                {"kind": "image", "box": box, "evidence_id": "e_unknown"}]}])


def test_canvas_supports_native_chart_next_to_text():
    data = render_presentation("Overview", [{"layout": "canvas", "title": "Activity", "blocks": [
        {"kind": "text", "box": [0, 10, 30, 60], "text": "Orders rose"},
        {"kind": "chart", "box": [35, 0, 65, 100], "categories": ["A", "B"],
         "series": [{"name": "Orders", "values": [1, 3]}]},
    ]}])
    page = Presentation(BytesIO(data)).slides[0]
    assert any(s.has_chart for s in page.shapes)


def test_workbook_multiple_series_and_missing_reference():
    data = render_workbook([{"name": "Trend", "rows": [["Time", "X", "Y"], ["Morning", 4, 3], ["Night", 6, 2], ["Total", 10, 5]], "total_rows": [4],
                             "chart": {"type": "line", "title": "Volume", "value_columns": [2, 3], "position": "below"}}])
    chart = load_workbook(BytesIO(data)).active._charts[0]
    assert len(chart.series) == 2 and chart.anchor._from.row >= 4
    assert chart.anchor.to.col == 3
    assert chart.series[0].val.numRef.f.endswith("$B$2:$B$3")
    bad = render_workbook([{"name": "Check", "rows": [["Inputs"], [2]], "formulas": {"A3": "=Missing!A1"}}])
    details, _ = review_artifact("result.xlsx", bad)
    assert "A3" in str(details["blocking"])


def test_review_reports_unseen_pages_without_a_vision_model():
    data = render_workbook([{"name": f"Sheet{i}", "rows": [["Item"], [1]]} for i in range(5)])
    info, images = review_artifact("demo.xlsx", data)
    assert info["next_start_page"] == 4 and not images
    assert review_artifact("demo.xlsx", data, start=4)[0]["next_start_page"] is None


def test_visual_review_follows_revised_slide_and_older_ids_expire(tmp_path):
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    review = OfficeReview(sessions, reports_for(sessions), sid, EvidenceRegistry(sid))
    slides = [{"title": f"Topic {i}", "bullets": ["Sample finding"]} for i in range(6)]
    first, _ = review.execute({"format": "pptx", "slides": slides}, visual=True)
    assert first["review"]["next_start_page"] == 5
    revised, previews = review.execute({
        "action": "revise", "draft_id": first["draft_id"],
        "edits": [{"index": 6, "content": {"title": "Changed heading", "bullets": ["New result"]}}],
    }, visual=True)
    assert revised["review"]["pages"][0]["page"] == 6
    assert "Changed heading" in revised["review"]["pages"][0]["text"]
    if revised["review"]["view"] == "rendered_pages":
        assert len(previews) == 1


def test_office_review_drops_images_from_older_tool_results():
    from src.chatbox.agent import _office_preview_content
    previous = [{"role": "tool", "_office_preview": True, "content": [
        {"type": "text", "text": "Reviewed"}, {"type": "image_url", "image_url": {"url": "old"}}]}]
    new = _office_preview_content(previous, "Revised", [b"test"])
    assert new[0]["text"] == "Revised" and new[1]["image_url"]["url"].startswith("data:image/jpeg")
    assert previous == [{"role": "tool", "content": "Reviewed"}]


def test_workspace_native_chart_allows_only_linked_chart_data():
    from zipfile import ZipFile
    from src.analysis_workspace.artifacts import validate_delivery

    data = render_presentation("Draft", [{"layout": "chart", "title": "Counts",
        "categories": ["One", "Two"], "series": [{"name": "Readings", "values": [3, 5]}]}])
    assert validate_delivery("draft.pptx", data) == data
    stream = BytesIO(data)
    with ZipFile(stream, "a") as archive:
        archive.writestr("ppt/embeddings/other.xlsx", render_workbook([{"name": "Other", "rows": [["Info"]]}]))
    with pytest.raises(ValueError):
        validate_delivery("draft.pptx", stream.getvalue())
