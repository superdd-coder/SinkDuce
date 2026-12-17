from io import BytesIO

import pytest

from src.chat_outputs.office import render_presentation, render_workbook
from src.chat_outputs.service import publish_output
from src.chat_attachments.store import for_sessions
from src.db.sessions import SessionStore


def test_powerpoint_contains_editable_text_table_and_chart():
    from pptx import Presentation

    data = render_presentation("Sample", [
        {"layout": "cover", "title": "样例"},
        {"layout": "two_column", "title": "Results", "bullets": ["左栏"], "right": ["Right"]},
        {"layout": "table", "title": "Data", "rows": [["Name", "Value"], ["Item", 12]]},
        {"layout": "chart", "title": "Trend", "categories": ["A", "B"],
         "series": [{"name": "Sample", "values": [2, 5]}]},
    ])
    deck = Presentation(BytesIO(data))
    assert len(deck.slides) == 4
    assert any(shape.has_text_frame and "左栏" in shape.text for shape in deck.slides[1].shapes)
    table_shape = next(shape for shape in deck.slides[2].shapes if shape.has_table)
    assert table_shape.height < 3 * 914400
    assert str(table_shape.table.cell(0, 0).fill.fore_color.rgb) == "183F35"
    chart = next(shape.chart for shape in deck.slides[3].shapes if shape.has_chart)
    assert chart.value_axis.minimum_scale == 0
    assert not chart.has_title


def test_workbook_preserves_native_data_and_separates_formula_from_text():
    from openpyxl import load_workbook

    data = render_workbook([{"name": "Metrics", "rows": [["Label", "Total"], ["=1+1", 3]],
                             "formulas": {"B3": "=SUM(B2:B2)"}}])
    sheet = load_workbook(BytesIO(data)).active
    assert sheet["A2"].value == "=1+1" and sheet["A2"].data_type == "s"
    assert sheet["B2"].data_type == "n"
    assert sheet["B3"].data_type == "f"
    with pytest.raises(ValueError):
        render_workbook([{"name": "Metrics", "rows": [["X"]], "formulas": {"A2": "=HYPERLINK(\"https://example.test\",\"x\")"}}])


def test_generated_output_is_session_scoped_reused_and_downloadable_as_bytes(tmp_path):
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    session = sessions.create_session()
    content = render_workbook([{"name": "Sheet", "rows": [["Data"], [25]]}])
    first = publish_output(sessions, session.id, "sample.xlsx", content, operation="trial", source={})
    second = publish_output(sessions, session.id, "sample.xlsx", content, operation="trial", source={})
    assert first == second
    store = for_sessions(sessions)
    assert store.source_path(session.id, first["id"]).read_bytes() == content
    assert store.get(session.id, first["id"]).generated is not None
    assert store.list(session.id, bound_only=True) == []
    sessions.delete_session(session.id)
    with pytest.raises(FileNotFoundError):
        publish_output(sessions, session.id, "sample.xlsx", content, operation="trial", source={})


def test_republishing_a_missing_source_returns_a_downloadable_file(tmp_path):
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    store = for_sessions(sessions)
    content = b"inventory"
    first = publish_output(sessions, sid, "inventory.txt", content, operation="export", source={})
    store.source_path(sid, first["id"]).unlink()
    next_file = publish_output(sessions, sid, "inventory.txt", content, operation="export", source={})
    assert store.source_path(sid, next_file["id"]).read_bytes() == content
    assert publish_output(sessions, sid, "inventory.txt", content, operation="export", source={}) == next_file


def test_word_delivery_uses_writer_revision(tmp_path):
    from docx import Document
    from src.chat_outputs.service import build_office_output
    from src.chatbox.citations import EvidenceRegistry
    from src.reports.store import for_sessions as reports_for

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    session = sessions.create_session()
    reports = reports_for(sessions)
    reports.start_session(session.id)
    reports = reports.bind_session(session.id)
    saved = reports.save(session.id, "Sample", "## Summary\n\nVisible result.", [])
    first = build_office_output(sessions, reports, session.id,
                                {"format": "docx", "report_id": saved["id"], "revision": saved["revision"]},
                                EvidenceRegistry(session.id))
    result = Document(for_sessions(sessions).source_path(session.id, first["id"]))
    assert any(paragraph.text == "Visible result." for paragraph in result.paragraphs)
    assert first["filename"] == "Sample.docx"


def test_presentation_preview_checks_a_rendered_slide():
    from src.chat_attachments.rendering import office_binary
    from src.chat_outputs.office import presentation_preview

    if not office_binary():
        pytest.skip("LibreOffice is unavailable")
    specs = [{"layout": "cover", "title": "Sample", "bullets": ["Editable text"]},
             {"layout": "two_column", "title": "分析摘要", "bullets": ["样例"], "right": ["结论"]}]
    preview = presentation_preview(render_presentation("Sample", specs), specs)
    assert preview and preview.startswith(b"%PDF")


@pytest.mark.parametrize("disconnect_during_review,visual", [(False, False), (True, False), (False, True)])
def test_preview_office_output_has_a_private_download_and_is_removed_on_reset(tmp_path, monkeypatch, disconnect_during_review, visual):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.agent_workspace.preview_store import PreviewStore
    from src.agent_workspace.store import WorkspaceStore
    from src.api.routes import agent_workspace as route
    from src.chatbox.agent import ChatboxAgent

    preview_id = "a" * 32
    store = WorkspaceStore(tmp_path / "agents.db")
    previews = PreviewStore(tmp_path / "previews")
    calls = 0

    def complete(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            tool = SimpleNamespace(index=0, id="call_file", function=SimpleNamespace(
                name="generate_office_file", arguments='{"format":"xlsx","title":"Sample","sheets":[{"name":"Data","rows":[["Value"],[2]]}]}'))
            delta = SimpleNamespace(content=None, reasoning_content=None, tool_calls=[tool])
            finish = "tool_calls"
        elif calls in ({2, 3} if disconnect_during_review else {2}):
            import json

            content = next(m["content"] for m in reversed(kwargs["messages"]) if m["role"] == "tool")
            if visual:
                assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
                content = content[0]["text"]
            draft = json.loads(content)
            assert draft["status"] == "review_required"
            tool = SimpleNamespace(index=0, id="call_publish", function=SimpleNamespace(
                name="generate_office_file", arguments=json.dumps({"action": "publish", "draft_id": draft["draft_id"]})))
            delta = SimpleNamespace(content=None, reasoning_content=None, tool_calls=[tool])
            finish = "tool_calls"
            if calls == 2 and disconnect_during_review:
                import httpx

                def interrupted():
                    tool.function.arguments = '{"action":"publish","draft_id":'
                    yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=None)])
                    raise httpx.RemoteProtocolError("incomplete chunked read")

                return interrupted()
        else:
            delta = SimpleNamespace(content="Saved the file.", reasoning_content=None, tool_calls=None)
            finish = "stop"
        return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish)])])

    llm = SimpleNamespace(_model="model", supports_vision=visual, _client=SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete))))
    sessions = SessionStore(str(tmp_path / "main.db"))
    monkeypatch.setattr(route, "workspace_store", lambda: store)
    monkeypatch.setattr(route, "preview_store", lambda: previews)
    monkeypatch.setattr(route, "resolve_provider", lambda _: llm)
    monkeypatch.setattr(route.services, "chatbox_agent", ChatboxAgent(sessions, llm, None))
    app = FastAPI()
    app.include_router(route.router)
    with TestClient(app) as client:
        response = client.post("/agent-workspace/preview", json={
            "draft": {"name":"Sample", "provider_id":"provider", "model":"model",
                      "tool_ids":["generate_office_file"]},
            "preview_id": preview_id, "message": "Generate a workbook.",
        })
        assert response.status_code == 200
        import json

        events = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines()
                  if line.startswith("data: ")]
        event = next(item for item in events if item["type"] == "done")
        assert any(item["type"] == "token" for item in events[:events.index(event)])
        outputs = [item for item in events if item["type"] == "file_output"]
        assert len(outputs) == 1
        assert event["file_changes"] == outputs[0]["file_changes"]
        assert not any(item["type"] == "error" for item in events)
        assert calls == (4 if disconnect_during_review else 3)
        file_id = event["file_changes"][0]["id"]
        url = f"/agent-workspace/previews/{preview_id}/files/{file_id}"
        downloaded = client.get(url)
        assert downloaded.status_code == 200
        assert downloaded.content.startswith(b"PK")
        assert client.delete(f"/agent-workspace/previews/{preview_id}").status_code == 204
        assert client.get(url).status_code == 404
    assert sessions.list_sessions() == []


def test_financial_workbook_accepts_editable_internal_formulas():
    from openpyxl import load_workbook
    from src.analysis_workspace.artifacts import validate_delivery

    data = render_workbook([
        {"name": "Inputs", "rows": [["Rate"], [0.08]]},
        {"name": "Cash Flow", "rows": [["Year", "Cash"], [0, -20], [1, 15], [2, 15]],
         "formulas": {"B5": "=NPV(Inputs!A2,B3:B4)+B2", "B6": "=IRR(B2:B4)"}},
    ])
    assert validate_delivery("model.xlsx", data) == data
    assert load_workbook(BytesIO(data))["Cash Flow"]["B5"].value == "=NPV(Inputs!A2,B3:B4)+B2"
    with pytest.raises(ValueError):
        render_workbook([{"name": "Input", "rows": [["X"]],
                         "formulas": {"B2": "='[outside.xlsx]Sheet1'!A1"}}])


def test_financial_model_requests_default_to_workbooks():
    from src.chat_outputs.service import requests_financial_workbook

    assert requests_financial_workbook("帮我做一个 financialmodel")
    assert requests_financial_workbook("生成财务模型")
    assert requests_financial_workbook("Build a financial model from the uploaded CSV data")
    assert not requests_financial_workbook("Build a financial model and export it as CSV")
    assert not requests_financial_workbook("解读这份财务模型")
    assert not requests_financial_workbook("用 CSV 格式输出财务模型")


def test_workbook_intent_survives_repeated_retries_and_can_be_replaced():
    from src.chat_outputs.service import requests_financial_workbook

    earlier = ["Build a financial model.", "Try again.", "It still failed."]
    assert requests_financial_workbook("Try again.", earlier)
    assert requests_financial_workbook("生成 Excel 工作簿")
    assert not requests_financial_workbook("Try again.", [*earlier, "Export the financial model as CSV."])


def test_native_workbook_recovers_a_single_trailing_formula_separator():
    from openpyxl import load_workbook

    data = render_workbook([{"name": "Model", "rows": [["Value"], [5]],
                             "formulas": {"B2": "=IF(A2=0,0,-A2),"}}])
    assert load_workbook(BytesIO(data)).active["B2"].value == "=IF(A2=0,0,-A2)"
    with pytest.raises(ValueError, match="B2"):
        render_workbook([{"name": "Model", "rows": [["Value"]],
                          "formulas": {"B2": '=WEBSERVICE("https://example.test"),'}}])


def test_workspace_workbooks_reject_invalid_formula_xml():
    from openpyxl import Workbook
    from src.analysis_workspace.artifacts import validate_delivery

    book = Workbook()
    book.active["B2"] = "= 1,200 units/day"
    stream = BytesIO()
    book.save(stream)
    with pytest.raises(ValueError, match="B2"):
        validate_delivery("sample.xlsx", stream.getvalue())


def test_model_workbook_has_editable_drivers_and_typed_formatting():
    from openpyxl import load_workbook
    from src.analysis_workspace.artifacts import validate_delivery

    specs = [
        {"name": "Inputs", "role": "inputs", "rows": [["Rate", "Value"], ["Annual rate", 0.05]],
         "number_formats": {"B2": "percent"}},
        {"name": "Outputs", "role": "summary", "rows": [["Measure", "Value"], ["Rate", None]],
         "formulas": {"B2": "=Inputs!B2"}, "number_formats": {"B2": "percent"}, "total_rows": [2]},
    ]
    data = render_workbook(specs)
    assert validate_delivery("sample.xlsx", data, require_formula_links=True) == data
    wb = load_workbook(BytesIO(data))
    assert wb["Inputs"]["B2"].number_format == "0.0%"
    assert wb["Inputs"]["B2"].font.color.rgb[-6:] == "1D4ED8"
    assert wb["Outputs"]["B2"].font.bold
    assert wb["Outputs"].sheet_view.showGridLines is False
    assert wb["Outputs"]["B2"].value == "=Inputs!B2"
    static = render_workbook([{"name": "Static", "rows": [["Value"], [5]]}])
    with pytest.raises(ValueError, match="linked formulas"):
        validate_delivery("sample.xlsx", static, require_formula_links=True)



def test_word_omits_empty_sources_section():
    from docx import Document
    from src.reports.rendering import render_docx

    data = render_docx({"title": "Review", "markdown": "## Results\n\nNo source is needed.", "citations": []})
    assert not any(paragraph.text.endswith("/ Sources") for paragraph in Document(BytesIO(data)).paragraphs)


def test_office_review_renders_actual_draft_and_publishes_only_revised_bytes(tmp_path):
    from openpyxl import load_workbook
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry
    from src.reports.store import for_sessions as reports_for_sessions

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    evidence = EvidenceRegistry(sid)
    review = OfficeReview(sessions, reports_for_sessions(sessions), sid, evidence)
    first, images = review.execute({
        "action": "draft", "format": "xlsx", "title": "Review example",
        "sheets": [{"name": "Summary", "rows": [["Metric", "Value"], ["Before", 3]]},
                   {"name": "Sources", "rows": [["Label"], ["Source A"]]}],
    })
    assert first["status"] == "review_required"
    assert first["review"]["sheets"][0]["sample"][1]["cells"][0] == "Before"
    assert not images
    assert not for_sessions(sessions).list(sid)

    revised, _ = review.execute({
        "action": "revise", "draft_id": first["draft_id"],
        "edits": [{"index": 1, "content": {"name": "Summary", "rows": [["Metric", "Value"], ["After", 7]]}}],
    })
    assert not for_sessions(sessions).list(sid)
    assert revised["review"]["sheets"][0]["sample"][1]["cells"][0] == "After"
    with pytest.raises(ValueError, match="latest reviewed draft"):
        review.execute({"action": "publish", "draft_id": first["draft_id"]})

    delivered, _ = review.execute({"action": "publish", "draft_id": revised["draft_id"]})
    file = delivered["files"][0]
    path = for_sessions(sessions).source_path(sid, file["id"])
    workbook = load_workbook(BytesIO(path.read_bytes()), read_only=True)
    assert workbook["Summary"]["B2"].value == 7
    assert workbook["Sources"]["A2"].value == "Source A"
    assert review.execute({"action": "publish", "draft_id": revised["draft_id"]})[0] == delivered


def test_office_review_provides_raster_preview_of_generated_workbook(tmp_path):
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry
    from src.reports.store import for_sessions as reports_for_sessions
    from PIL import Image

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    review = OfficeReview(sessions, reports_for_sessions(sessions), sid, EvidenceRegistry(sid))
    result, images = review.execute({
        "format": "xlsx", "title": "Example",
        "sheets": [{"name": "Inputs", "rows": [["Metric", "Amount"], ["Growth", .12]],
                   "number_formats": {"B2": "percent"}}],
    }, visual=True)
    assert result["review"]["sheets"][0]["number_formats"] == ["0.0%"]
    assert len(images) == 1
    with Image.open(BytesIO(images[0])) as preview:
        assert preview.format == "JPEG"
        assert preview.width > 150
    assert not for_sessions(sessions).list(sid)


@pytest.mark.parametrize("kind", ["docx", "pptx"])
def test_document_and_slide_previews_follow_revised_content(tmp_path, kind):
    from src.chat_attachments.rendering import office_binary
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry
    from src.reports.store import for_sessions as reports_for_sessions

    if not office_binary():
        pytest.skip("Office preview renderer unavailable")
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    reports = reports_for_sessions(sessions)
    review = OfficeReview(sessions, reports, sid, EvidenceRegistry(sid))
    if kind == "docx":
        saved = reports.save(sid, "Operating update", "## Draft finding\n\nThe draft needs a clearer conclusion.", [])
        spec = {"report_id": saved["id"], "revision": saved["revision"]}
    else:
        spec = {"slides": [{"title": "Draft finding", "layout": "summary", "bullets": ["Initial layout"]}]}
    draft, _ = review.execute({"format": kind, "title": "Operating update", **spec})
    assert draft["review"]["view"] == "rendered_pages"
    assert any("Draft finding" in page["text"] for page in draft["review"]["pages"])
    if kind == "docx":
        updated = reports.save(sid, "Operating update", "## Final finding\n\nThe report now leads with the result.", [],
                               report_id=saved["id"], expected_revision=saved["revision"])
        change = {"revision": updated["revision"]}
    else:
        change = {"edits": [{"index": 1, "content": {"title": "Final finding", "layout": "summary",
                                                   "bullets": ["Clearer conclusion"]}}]}
    revised, images = review.execute({"action": "revise", "draft_id": draft["draft_id"], **change}, visual=True)
    assert any("Final finding" in page["text"] for page in revised["review"]["pages"])
    assert len(images) == 1 and not for_sessions(sessions).list(sid)
    result, _ = review.execute({"action": "publish", "draft_id": revised["draft_id"]})
    assert result["files"][0]["filename"].endswith(f".{kind}")


def test_workbook_range_styles_and_common_formulas():
    from openpyxl import load_workbook
    from src.analysis_workspace.artifacts import validate_delivery

    data = render_workbook([{
        "name": "Samples", "rows": [["Count", "Factor", "Result"], [4, .5], [6, .25]],
        "number_formats": {"$b$2:$C$9": "percent", "A:A": "decimal", "C3": "multiple"},
        "formulas": {"$c$2": "POWER(A2,B2)", "C3": "=INDEX(A2:A3,MATCH(A2,A2:A3,0))"},
        "total_rows": [1, 3, 9],
    }])
    validate_delivery("sample.xlsx", data, require_formula_links=True)
    sheet = load_workbook(BytesIO(data)).active
    assert sheet.max_row == 3 and sheet["C3"].font.bold
    assert sheet["B3"].number_format == "0.0%" and sheet["C3"].number_format == '0.0"x"'
    assert sheet["A2"].number_format.startswith("#,##0.00")
    assert sheet["C2"].value == "=POWER(A2,B2)"


def test_unlinked_model_can_be_revised_before_publication(tmp_path):
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    review = OfficeReview(sessions, None, sid, EvidenceRegistry(sid), formula_links=True)
    part = {"name": "Counts", "rows": [["X", "Y"], [3, "=A2*2"]]}
    draft, _ = review.execute({"format": "xlsx", "sheets": [part]})
    assert draft["review"]["blocking"] and "formulas" in str(draft["review"]["findings"])
    with pytest.raises(ValueError, match="linked formulas"):
        review.execute({"action": "publish", "draft_id": draft["draft_id"]})
    fixed, _ = review.execute({"action": "revise", "draft_id": draft["draft_id"],
                                "edits": [{"index": 1, "content": {**part, "formulas": {"B2": "=A2*2"}}}]})
    assert review.execute({"action": "publish", "draft_id": fixed["draft_id"]})[0]["files"]


def test_import_diagnostic_names_library_without_traceback():
    from src.analysis_workspace.service import analysis_diagnostic
    hint = analysis_diagnostic(1, "ImportError: cannot import name 'Example' from 'openpyxl.styles' (/private/x)")
    assert "Example" in hint and "openpyxl.styles" in hint and "private" not in hint


def test_workbook_reports_unknown_functions_and_rejects_incomplete_expressions():
    from src.chat_outputs.office import is_supported_formula

    with pytest.raises(ValueError, match="UNKNOWNFUNC"):
        render_workbook([{"name": "Counts", "rows": [["X"]], "formulas": {"A2": "=UNKNOWNFUNC(A1)"}}])
    for expr in ("=SUM(A1", "=A1+", "=A1,B2", "=A1;", "=A1 B2"):
        assert not is_supported_formula(expr)


def test_dense_presentation_paginates_without_losing_text_or_source_mapping():
    from pptx import Presentation
    from src.chat_outputs.office import presentation_preview
    from src.chat_attachments.rendering import office_binary

    lines = [f"条目{i} " + "记录变化并核对统计口径，确保结果可以复核。" * 3 for i in range(8)]
    specs = [{"layout": "cover", "title": "Test catalogue", "bullets": ["Alpha", "Beta", "Gamma", "Delta"]},
             {"layout": "two_column", "title": "Field observations", "bullets": lines,
              "right": ["Other observations"], "citations": ["e_abcdef1234567890"]}]
    data = render_presentation("Test", specs, sources={"e_abcdef1234567890": "__file__:fedcba1234567890"})
    deck = Presentation(BytesIO(data))
    assert len(deck.slides) > 2
    visible = "\n".join(s.text for page in deck.slides for s in page.shapes if s.has_text_frame)
    assert "Delta" in visible and "Other observations" in visible
    assert all(line in visible for line in lines)
    assert "__file__" not in visible and "e_abcdef" not in visible
    assert "e_abcdef" in deck.slides[-1].notes_slide.notes_text_frame.text
    if office_binary():
        assert presentation_preview(data, specs)


def test_table_continuations_keep_header_and_all_records():
    from pptx import Presentation

    rows = [["Group", "Observation"]] + [[str(i), "Checked against the previous reading " * 2] for i in range(14)]
    deck = Presentation(BytesIO(render_presentation("Sample", [{"layout": "table", "title": "Checks", "rows": rows}])))
    tables = [shape.table for slide in deck.slides for shape in slide.shapes if shape.has_table]
    assert len(tables) > 1 and all(t.cell(0, 0).text == "Group" for t in tables)
    assert [r.cells[0].text for t in tables for r in list(t.rows)[1:]] == [r[0] for r in rows[1:]]


def test_sheet_presentation_respects_formulas_and_sections():
    from openpyxl import load_workbook

    data = render_workbook([{"name": "Overview", "role": "summary",
                             "rows": [["Item", "Units", "Details"], ["Monthly readings"], ["Base", 9, "Sample " * 20],
                                      ["Combined", None, ""]], "formulas": {"B4": "=SUM(B3:B3)"}, "total_rows": [4]}])
    sheet = load_workbook(BytesIO(data)).active
    assert sheet.row_dimensions[3].height > 28
    assert sheet["A2"].font.bold and sheet["B4"].value == "=SUM(B3:B3)"
    assert sheet.sheet_properties.pageSetUpPr.fitToPage
    assert sheet.page_setup.fitToWidth == 1 and sheet.print_title_rows


def test_invalid_sheet_does_not_force_resending_entire_workbook(tmp_path):
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    review = OfficeReview(sessions, None, sid, EvidenceRegistry(sid))
    bad = {"name": "Values", "rows": [["Count"], [12]], "formulas": {"A3": "=MISSING(A2)"}}
    response, _ = review.execute({"format": "xlsx", "sheets": [{"name": "Other", "rows": [["Start"]]}, bad]})
    assert response["status"] == "revision_required" and "sheet 2" in response["error"].lower()
    with pytest.raises(ValueError):
        review.execute({"action": "publish", "draft_id": response["draft_id"]})
    fixed, _ = review.execute({"action": "revise", "draft_id": response["draft_id"],
                                "edits": [{"index": 2, "content": {**bad, "formulas": {"A3": "=SUM(A2)"}}}]})
    assert fixed["review"]["worksheet_count"] == 2


def test_brief_has_editable_metrics_and_fits_one_page():
    from pptx import Presentation

    specs = [{"title": "Latest results", "layout": "summary",
              "metrics": [{"value": "42%", "label": "Share"}, {"value": "17", "label": "Samples"}],
              "bullets": ["First finding", "Next step"]}]
    deck = Presentation(BytesIO(render_presentation("Brief", specs)))
    assert len(deck.slides) == 1
    text = [s.text for s in deck.slides[0].shapes if s.has_text_frame]
    assert {"42%", "Share", "17", "Samples", "Next step"}.issubset(text)


def test_dense_slide_review_maps_pages_to_original_edits(tmp_path):
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    review = OfficeReview(sessions, None, sid, EvidenceRegistry(sid))
    result, _ = review.execute({"format": "pptx", "slides": [
        {"title": "Summary", "bullets": ["Word " * 395]},
        {"title": "Conclusions", "bullets": ["Check results"]}]})
    indices = result["review"]["slide_indices"]
    assert len(indices) >= 3 and indices[:-1] == [1] * (len(indices) - 1) and indices[-1] == 2
