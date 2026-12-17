import os
from tempfile import TemporaryDirectory
from pathlib import Path

import pytest

from src.analysis_workspace.protocol import safe_name
from src.analysis_workspace.runner import Limits, Runner


def test_worker_filenames_are_single_components():
    assert safe_name("分析.xlsx") == "分析.xlsx"
    for name in ("../outside", "folder/data", "/data", "..", "a\\b", "name\0bad"):
        with pytest.raises(ValueError):
            safe_name(name)


def test_workspace_output_paths_are_bounded_and_relative():
    from src.analysis_workspace.protocol import safe_output_path

    assert safe_output_path("tables/v1/report.xlsx") == "tables/v1/report.xlsx"
    assert safe_output_path("/work/tables/result.xlsx") == "tables/result.xlsx"
    for value in ("/inputs/contact.csv", "/work/../tmp/out", "a/../b", "a//b", "a/./b",
                  "a/.private/b", "a/secret\\file", ".analysis-state", "a/b/", "/work/"):
        with pytest.raises(ValueError):
            safe_output_path(value)


@pytest.fixture
def runner_socket():
    with TemporaryDirectory(prefix="sd-run-", dir="/tmp") as location:
        yield Path(location) / "runner.sock"


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_nested_word_results_with_readonly_skill_assets(runner_socket, tmp_path, monkeypatch):
    import json
    from io import BytesIO
    from docx import Document
    from src.agent_workspace.models import SkillDraft
    from src.agent_workspace.service import AgentRuntime
    from src.agent_workspace.store import WorkspaceStore
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.chat_attachments.store import for_sessions
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore
    from src.identity import get_actor

    db = SessionStore(str(tmp_path / "sessions.db"))
    sid = db.create_session().id
    evidence = EvidenceRegistry(sid)
    store = WorkspaceStore(tmp_path / "skills.db")
    doc = Document()
    doc.add_heading("Workshop inventory", level=1)
    template = BytesIO()
    doc.save(template)
    script = b"""
from pathlib import Path
from docx import Document
base = Path(__file__).parents[1]
folder = Path('reports/out')
folder.mkdir(parents=True)
for name in ['counts.docx', 'supplies.docx']:
    document = Document(base / 'assets/template.docx')
    document.add_paragraph((base / 'references/note.txt').read_text())
    document.save(folder / name)
Path('alias').symlink_to(folder)
(folder / 'shortcut.docx').symlink_to('counts.docx')
Path('.cache').mkdir()
Path('.cache/hidden.txt').write_text('ignored')
"""
    skill = store.create_skill(get_actor(), SkillDraft.from_folder([
        ("SKILL.md", BytesIO(b"---\nname: inventory\ndescription: List items\n---\nUse the template.")),
        ("assets/template.docx", BytesIO(template.getvalue())), ("scripts/build.py", BytesIO(script)),
        ("references/note.txt", BytesIO(b"Checked items")),
    ]))
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        turn = AnalysisTurn(db, sid)
        turn.runtime = AgentRuntime(WorkspaceStore(store.path), get_actor())
        ref = turn.runtime.read_skill({"skill_id": skill.id, "resource": "references/note.txt"})
        assert json.loads(ref)["content"] == "Checked items"
        try:
            code = f"import runpy; runpy.run_path('/inputs/skills/{skill.id}/scripts/build.py')"
            result = await turn.run({"code": code}, evidence)
            assert result["returncode"] == 0, result
            assert result["files"] == ["reports/out/counts.docx", "reports/out/supplies.docx"]
            for path in ["alias/counts.docx", "reports/out/shortcut.docx"]:
                with pytest.raises(ValueError):
                    await turn._call("output", filename=path)
            args = {"filenames": ["counts.docx", "/work/reports/out/supplies.docx"],
                    "inspect_filename": "supplies.docx"}
            review = await turn.publish(args, evidence, review_office=True)
            saved = await turn.publish({**args, "review_id": review["review_id"]}, evidence, review_office=True)
            assert [f["filename"] for f in saved["files"]] == ["counts.docx", "supplies.docx"]
            for f in saved["files"]:
                source = for_sessions(db).source_path(sid, f["id"])
                assert Document(source).paragraphs[-1].text == "Checked items"
            await turn.run({"code": "open('reports/counts.docx','w').write('test')"}, evidence)
            with pytest.raises(ValueError, match="ambiguous"):
                await turn.publish({"filenames": ["counts.docx"]}, evidence)
        finally:
            await turn.close()
        assert not runner.jobs


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_real_worker_is_ephemeral_and_ignores_host_environment(runner_socket):
    from src.analysis_workspace.protocol import request
    from src.analysis_workspace.runner import serve

    socket = runner_socket
    image = os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"]
    runner = await Runner.create(image, socket, Limits(ttl=45, step_timeout=10))
    async with serve(socket, runner):
        started, _ = await request(socket, "start", actor="sample")
        job = started["id"]
        await request(socket, "input", job=job, filename="source.csv", payload=b"amount\n4\n")
        one, _ = await request(socket, "run", job=job, payload=b"""
from pathlib import Path
from socket import AF_INET, SOCK_STREAM, socket
from os import environ
assert 'SINKDUCE_ANALYSIS_SOCKET' not in environ
assert not Path('/app/data').exists()
try:
    Path('/inputs/source.csv').write_text('changed')
except PermissionError:
    pass
else:
    raise AssertionError('input must be read-only')
try:
    socket(AF_INET, SOCK_STREAM).connect(('192.0.2.1', 443))
except OSError:
    pass
else:
    raise AssertionError('network must be disabled')
Path('result.csv').write_text(Path('/inputs/source.csv').read_text())
Path('sample_helper.py').write_text('def value(): return 7\\n')
""")
        assert one["returncode"] == 0, one
        two, _ = await request(socket, "run", job=job, payload=b"from sample_helper import value\nassert value() == 7\nfrom pathlib import Path\nprint(Path('result.csv').read_text())")
        assert two["returncode"] == 0 and "amount" in two["text"], two
        _, data = await request(socket, "output", job=job, filename="result.csv")
        assert data == b"amount\n4\n"
        await request(socket, "close", job=job)
        assert not runner.jobs
        fresh, _ = await request(socket, "start", actor="sample")
        two, _ = await request(socket, "run", job=fresh["id"], payload=b"from pathlib import Path\nassert not Path('result.csv').exists()")
        assert two["returncode"] == 0
        await request(socket, "close", job=fresh["id"])


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_two_turns_use_published_data_and_reap_workspaces(runner_socket, tmp_path, monkeypatch):
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn, conversation_files
    from src.chat_attachments.store import for_sessions
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    image = os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"]
    runner = await Runner.create(image, runner_socket, Limits(ttl=45, step_timeout=10))
    sessions = SessionStore(str(tmp_path / "sessions.db"))
    chat = sessions.create_session()
    other = sessions.create_session()
    attachments = for_sessions(sessions)
    source = attachments.create(chat.id, "sample.csv", b"region,value\nA,4\nB,5\n")
    attachments.update(chat.id, source.id, status="ready", bound=True)
    evidence = EvidenceRegistry(chat.id)

    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        turn = AnalysisTurn(sessions, chat.id)
        staged = await turn.run({"stage_only": True, "input_ids": [source.id]}, evidence)
        internal_path = staged["inputs"][source.id]
        first = await turn.run({"code": f"""
import pandas as pd
from pathlib import Path
table = pd.read_csv({internal_path!r})
assert table["value"].sum() == 9
table.assign(adjusted=table["value"] * 2).to_csv("adjusted.csv", index=False)
Path("discarded.txt").write_text("intermediate")
"""}, evidence)
        assert first["returncode"] == 0, first
        failed = {"code": 'print("x" * 30000)\nraise ValueError("Private runtime detail")'}
        diagnostic = await turn.run(failed, evidence)
        assert diagnostic["returncode"] == 1
        assert "ValueError" in diagnostic["diagnostic"] and "line 2" in diagnostic["diagnostic"]
        assert "Private runtime detail" not in diagnostic["diagnostic"]
        assert "Private runtime detail" in diagnostic["text"]
        with pytest.raises(ValueError, match="already failed"):
            await turn.run(failed, evidence)
        assert (await turn.run({"code": "print(4)"}, evidence))["returncode"] == 0
        result = await turn.publish({"filenames": ["adjusted.csv"]}, evidence)
        saved = result["files"][0]
        assert saved["filename"] == "adjusted.csv"
        await turn.close()
        assert not runner.jobs
        assert {file["filename"] for file in conversation_files(sessions, chat.id)} == {
            "sample.csv", "adjusted.csv", "analysis.py",
        }
        blocked = AnalysisTurn(sessions, other.id)
        try:
            with pytest.raises(ValueError, match="unavailable"):
                await blocked.run({"stage_only": True, "input_ids": [saved["id"]]}, EvidenceRegistry(other.id))
        finally:
            await blocked.close()

        follow_up = AnalysisTurn(sessions, chat.id)
        next_stage = await follow_up.run({"stage_only": True, "input_ids": [saved["id"]]}, evidence)
        adjusted = next_stage["inputs"][saved["id"]]
        next_result = await follow_up.run({"code": f"""
import pandas as pd
from pathlib import Path
assert not Path("discarded.txt").exists()
assert pd.read_csv({adjusted!r})["adjusted"].sum() == 18
"""}, evidence)
        assert next_result["returncode"] == 0, next_result
        await follow_up.close()
        assert not runner.jobs


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_worker_timeout_releases_reserved_capacity(runner_socket):
    from src.analysis_workspace.protocol import request
    from src.analysis_workspace.runner import serve

    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket,
                                 Limits(concurrent=1, ttl=20, step_timeout=1))
    async with serve(runner_socket, runner):
        job, _ = await request(runner_socket, "start", actor="sample")
        with pytest.raises(ValueError, match="busy"):
            await request(runner_socket, "start", actor="other")
        with pytest.raises(ValueError, match="timed out"):
            await request(runner_socket, "run", job=job["id"], payload=b"import time\ntime.sleep(10)")
        assert not runner.jobs


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="worker image required")
async def test_timeout_starts_fresh_job_and_restages_inputs(runner_socket, tmp_path, monkeypatch):
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.chat_attachments.store import for_sessions
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    store = for_sessions(sessions)
    source = store.create(sid, "batch.csv", b"count\n4\n")
    store.update(sid, source.id, status="ready", bound=True)
    evidence = EvidenceRegistry(sid)
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket,
                                 Limits(concurrent=1, ttl=30, step_timeout=2))
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        turn = AnalysisTurn(sessions, sid)
        await turn.run({"input_ids": [source.id], "code": "state['n'] = 3"}, evidence)
        previous = turn.job
        slow = {"code": "import time; time.sleep(10)"}
        with pytest.raises(ValueError, match="timed out"):
            await turn.run(slow, evidence)
        assert turn.job is None and not runner.jobs
        with pytest.raises(ValueError, match="already timed out"):
            await turn.run(slow, evidence)
        retry = {"code": """
from pathlib import Path
assert next(Path('/inputs').glob('*-batch.csv')).read_text().strip().endswith('4')
assert state['n'] == 3
"""}
        assert (await turn.run(retry, evidence))["returncode"] == 0
        assert turn.job != previous
        await runner.close(turn.job)
        with pytest.raises(ValueError, match="expired"):
            await turn.run(retry, evidence)
        assert turn.job is None
        assert (await turn.run(retry, evidence))["returncode"] == 0
        await turn.close()


def test_only_unambiguous_requested_office_results_can_be_recovered():
    from src.analysis_workspace.service import requested_office_output

    assert requested_office_output("生成一个 PPT 文件") == ".pptx"
    assert requested_office_output("Make a PowerPoint presentation") == ".pptx"
    assert requested_office_output("请做一份 Word 文档") == ".docx"
    assert requested_office_output("Create an Excel workbook") == ".xlsx"
    for text in ("Read the deck", "不要生成 PPT", "做个 PPT 大纲就行", "Make a deck but do not publish it",
                 "Make an Excel and a PPTX", "只分析一下 PPT，先不要输出文件"):
        assert not requested_office_output(text)


@pytest.mark.asyncio
async def test_checkpoint_rejects_ambiguous_corrupt_blocked_or_revoked_files(tmp_path, monkeypatch):
    from io import BytesIO
    from pptx import Presentation
    from src.analysis_workspace.service import AnalysisTurn
    from src.chat_attachments.store import for_sessions
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    evidence = EvidenceRegistry(sid)
    turn = AnalysisTurn(sessions, sid)
    turn.requested_suffix = ".pptx"
    turn.lost_job = "a" * 32
    turn.path = None
    for names in (["one.pptx", "two.pptx"], ["draft.pptx"], ["drafts/draft.pptx", "one.pptx"],
                  ["work.xlsx"], ["notes.py"]):
        turn.checkpoint = ("previous.pptx", b"old")
        turn.workspace_files = names
        turn.office_files = [name for name in names if name.endswith((".pptx", ".xlsx"))]
        await turn._checkpoint_office()
        assert turn.checkpoint is None
    turn.checkpoint = ("agenda.pptx", b"truncated")
    with pytest.raises(ValueError, match="Invalid Office"):
        await turn.deliver_checkpoint(evidence, check=lambda: None, require_formula_links=False)
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Agenda"
    data = BytesIO()
    deck.save(data)
    turn.checkpoint = ("agenda.pptx", data.getvalue())

    def revoke():
        raise PermissionError("revoked")

    with pytest.raises(PermissionError, match="revoked"):
        await turn.deliver_checkpoint(evidence, check=revoke, require_formula_links=False)
    monkeypatch.setattr("src.chat_outputs.review.review_artifact",
                        lambda *args, **kwargs: ({"blocking": ["outside page"]}, []))
    with pytest.raises(ValueError, match="blocking"):
        await turn.deliver_checkpoint(evidence, check=lambda: None, require_formula_links=False)
    assert not for_sessions(sessions).list(sid)


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
@pytest.mark.parametrize("scenario", ["csv", "skill", "workbook", "workbook-retry", "workbook-retry-build", "workbook-retry-repair",
                                      "slides-limit", "slides-stop", "slides-timeout", "slides-readback",
                                      "slides-review-limit", "slides-review-loop", "slides-retry", "slides-short-retry",
                                      "slides-implicit-format", "slides-ambiguous", "slides-no-delivery",
                                      "slides-nested", "slides-repair", "slides-repair-multiple"])
async def test_chat_stream_publishes_analysis_and_releases_the_job(runner_socket, tmp_path, monkeypatch, scenario):
    import json
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from src.analysis_workspace.runner import serve
    from src.api.routes import chat_attachments
    from src.api.routes import sessions as route
    from src.chat_attachments.store import for_sessions
    from src.chatbox.agent import ChatboxAgent
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    session = sessions.create_session()
    slides = scenario.startswith("slides-")
    financial_model = not slides and scenario not in {"csv", "skill"}
    retry = scenario.startswith("workbook-retry")
    if retry:
        from src.chatbox import agent as agent_module

        monkeypatch.setattr(agent_module, "_MAX_TOOL_ROUNDS", 1)
        sessions.add_message(session.id, "user", "Build a financial model.")
        sessions.add_message(session.id, "assistant", "The workbook is still pending.")
        sessions.add_message(session.id, "user", "It still failed.")
        sessions.add_message(session.id, "assistant", "The workbook is still pending.")
    store = for_sessions(sessions)
    attached = store.create(session.id, "measurements.csv", b"count\n2\n5\n")
    from src.chat_attachments.service import parse_attachment

    parse_attachment(store, session.id, attached.id)
    code = """
from pathlib import Path
import pandas as pd
source = next(Path("/inputs").glob("*-measurements.csv"))
value = int(pd.read_csv(source)["count"].sum())
Path("summary.csv").write_text(f"total\\n{value}\\n")
"""
    if financial_model and scenario != "workbook-retry-build":
        code += """
from openpyxl import Workbook
workbook = Workbook()
workbook.active.append(["Value", value])
workbook.active["B2"] = "=B1*2"
workbook.save("model.xlsx")
"""
    agent_args = {}
    model_rounds = []
    if scenario == "skill":
        from io import BytesIO
        from src.agent_workspace import service
        from src.agent_workspace.models import AgentDraft, SkillDraft
        from src.agent_workspace.store import WorkspaceStore
        from src.identity import get_actor

        workspace = WorkspaceStore(tmp_path / "agent.db")
        actor = get_actor()
        skill = workspace.create_skill(actor, SkillDraft.from_folder([
            ("SKILL.md", BytesIO(b"---\nname: totals\ndescription: Sum rows\n---\nUse the bundled script.")),
            ("scripts/report.py", BytesIO(code.encode())),
        ]))
        workspace.set_skill_state(actor, skill.id, False)
        preset = workspace.save_agent(actor, AgentDraft(
            name="Example", provider_id="p", model="sample-model", skill_ids=[skill.id],
            tool_ids=["run_python_analysis", "publish_analysis_files"],
        ))
        agent_args["agent_id"] = preset.id
        monkeypatch.setattr(service, "workspace_store", lambda: workspace)
        monkeypatch.setattr(service, "resolve_provider", lambda preset: llm)
        model_rounds.append(("load_agent_skill", {"skill_id": skill.id}))
        code = f"import runpy; runpy.run_path('/inputs/skills/{skill.id}/scripts/report.py')"
    if scenario == "csv":
        model_rounds.append(("run_python_analysis", {"code": 'raise ValueError("Private runtime detail")'}))
    if scenario == "workbook-retry-repair":
        code = code.replace('workbook.active["B2"] = "=B1*2"', 'workbook.active["B2"] = 14')
    model_rounds.append(("run_python_analysis", {"input_ids": [attached.id], "code": code}))
    if scenario == "workbook-retry-repair":
        model_rounds.append(("publish_analysis_files", {"filenames": ["model.xlsx"]}))
        model_rounds.append(("run_python_analysis", {"code": """
from openpyxl import load_workbook
book = load_workbook("model.xlsx")
book.active["B2"] = "=B1*2"
book.save("model.xlsx")
"""}))
    if not retry:
        model_rounds.append(("publish_analysis_files", {"filenames": ["summary.csv"]}))
    if scenario == "workbook-retry-build":
        model_rounds.append(("generate_office_file", {
            "format": "xlsx", "title": "model",
            "sheets": [{"name": "Model", "rows": [["Value", 7]], "formulas": {"B2": "=B1*2"}}],
        }))
    elif financial_model:
        model_rounds.append(("publish_analysis_files", {"filenames": ["model.xlsx"]}))
    if financial_model:
        name = "generate_office_file" if scenario == "workbook-retry-build" else "publish_analysis_files"
        model_rounds.append((name, {"action": "publish"} if name == "generate_office_file" else
                             {"filenames": ["model.xlsx"], "action": "publish"}))
    model_rounds.append(("answer", {}))
    if slides:
        from src.chatbox import agent as agent_module

        if scenario in {"slides-limit", "slides-review-limit", "slides-repair", "slides-repair-multiple"}:
            monkeypatch.setattr(agent_module, "_MAX_TOOL_ROUNDS", 1)
        if scenario in {"slides-retry", "slides-short-retry"}:
            sessions.add_message(session.id, "user", "生成一份 PPTX 文件。")
            sessions.add_message(session.id, "assistant", "上次没有生成文件。")
        if scenario == "slides-short-retry":
            sessions.add_message(session.id, "user", "请把文件发给我")
            sessions.add_message(session.id, "assistant", "上次没有发布。")
            monkeypatch.setattr(agent_module, "_MAX_TOOL_ROUNDS", 3)
        model_rounds = [("run_python_analysis", {"code": """
from pptx import Presentation
deck = Presentation()
deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Inventory"
deck.save("inventory.pptx")
open("notes.txt", "w").write("Scratch")
"""})]
        if scenario == "slides-short-retry":
            model_rounds.extend([("run_python_analysis", {"code": "print('checking')"})] * 2)
        if scenario == "slides-nested":
            model_rounds[0][1]["code"] = model_rounds[0][1]["code"].replace(
                'deck.save("inventory.pptx")', 'import os; os.makedirs("exports/tables"); deck.save("exports/tables/inventory.pptx")'
            )
        if scenario == "slides-ambiguous":
            model_rounds[0][1]["code"] += "deck.save('comparison.pptx')"
        if scenario == "slides-timeout":
            model_rounds.append(("run_python_analysis", {"code": "import time; time.sleep(10)"}))
        if scenario == "slides-repair-multiple":
            model_rounds[0][1]["code"] += """
import os
os.makedirs("out/v2")
deck.slides[0].shapes.title.text = "Restocking"
deck.save("out/v2/restocking.pptx")
"""
            for action in ("review", "publish"):
                model_rounds.append(("publish_analysis_files", {
                    "action": action, "filenames": ["inventory.pptx", "out/v2/restocking.pptx"],
                }))
        if scenario.startswith("slides-repair"):
            bad = ("run_python_analysis", {"code": "raise ValueError('private test data')"})
            model_rounds[:0] = [bad, bad]
        if scenario == "slides-review-limit":
            for action in ("review", "publish"):
                model_rounds.append(("publish_analysis_files", {"action": action, "filenames": ["inventory.pptx"]}))
        if scenario == "slides-review-loop":
            from src.chat_outputs import review

            model_rounds[0][1]["code"] += """
for number in range(2, 8):
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = f"Batch {number}"
deck.save("inventory.pptx")
"""
            preview_starts = []
            original_review = review.review_artifact

            def counted_review(*args, **kwargs):
                preview_starts.append(kwargs["start"])
                return original_review(*args, **kwargs)

            monkeypatch.setattr(review, "review_artifact", counted_review)
            for page in (1, 5, 1, 5, 1):
                model_rounds.append(("publish_analysis_files", {
                    "action": "inspect" if len(model_rounds) > 1 else "review",
                    "filenames": ["inventory.pptx"], "start_page": page,
                }))
        model_rounds.append(("answer", {}))
    model_rounds = iter(model_rounds)

    def complete(**kwargs):
        name, args = next(model_rounds)
        if not kwargs.get("stream"):
            assert name == "answer"
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="The analysis file is ready."))])
        if name != "answer":
            if scenario == "slides-repair" and name == "run_python_analysis" and "deck.save" in args.get("code", ""):
                assert any("failed step" in msg["content"] for msg in kwargs["messages"] if msg["role"] == "system")
            if retry and name != "run_python_analysis":
                names = {tool["function"]["name"] for tool in kwargs["tools"]}
                assert name in names
            if args.get("action") in {"publish", "inspect"}:
                draft = next(json.loads(m["content"]) for m in reversed(kwargs["messages"]) if m["role"] == "tool")
                assert draft["status"] == "review_required"
                field = "draft_id" if name == "generate_office_file" else "review_id"
                args = {**args, field: draft[field]}
            assert name in {tool["function"]["name"] for tool in kwargs["tools"]}
            call = SimpleNamespace(index=0, id=f"tool-{name}", function=SimpleNamespace(
                name=name, arguments=json.dumps(args)))
            delta = SimpleNamespace(content=None, reasoning_content=None, tool_calls=[call])
            finish = "tool_calls"
        else:
            delta = SimpleNamespace(content="The analysis file is ready.", reasoning_content=None, tool_calls=None)
            finish = "stop"
        return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish)])])

    llm = SimpleNamespace(_model="sample-model", _client=SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete))))
    monkeypatch.setattr(route.services, "session_store", sessions)
    monkeypatch.setattr(route.services, "chatbox_agent", ChatboxAgent(sessions, llm, None))
    app = FastAPI()
    app.include_router(route.router)
    app.include_router(chat_attachments.router)
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    if scenario in {"slides-timeout", "slides-readback"}:
        execute = runner._execute

        async def simulate(job, operation, header, payload):
            if scenario == "slides-timeout" and operation == "run" and b"time.sleep" in payload:
                raise TimeoutError()
            if scenario == "slides-readback" and operation == "render":
                raise ValueError("Office rendering failed. Check the file before publishing.")
            return await execute(job, operation, header, payload)

        monkeypatch.setattr(runner, "_execute", simulate)
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://example.test") as client:
            response = await client.post(f"/sessions/{session.id}/messages", json={
                "content": {
                    "slides-repair-multiple": "生成两份 PPTX 文件。",
                    "slides-retry": "请直接输出给我",
                    "slides-short-retry": "麻烦再做一次吧",
                    "slides-implicit-format": "请把分析结果整理成可下载的文件",
                    "slides-ambiguous": "生成一个 PPT 文件",
                    "slides-no-delivery": "请分析数据，不要输出文件。",
                    "csv": "Analyze this file.",
                    "skill": "Compute the column total.",
                    "workbook": "Build a financial model from the CSV data.",
                    "workbook-retry": "Try again.",
                    "workbook-retry-build": "Try again.",
                    "workbook-retry-repair": "Try again.",
                }.get(scenario, "生成一份 PPTX 文件。"),
                **agent_args,
                "attachment_ids": [attached.id],
            })
        assert response.status_code == 200
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        answer = "".join(event["content"] for event in events if event["type"] == "token")
        if scenario == "slides-review-loop":
            assert preview_starts == [1, 5]
            steps = [e["content"] for e in events if e["type"] == "tool_result"
                     and e["tool"] == "publish_analysis_files"]
            assert len(steps) == 3
            assert "1–4" in steps[0] and "5–7" in steps[1]
            assert "already" in steps[2].lower()
        if scenario.startswith("slides-repair"):
            assert "already failed" in response.text and "private test data" not in response.text
        if scenario == "slides-repair-multiple":
            from pptx import Presentation

            assert events[-1]["type"] == "done" and not runner.jobs
            changes = events[-1]["file_changes"]
            assert changes == sessions.get_messages(session.id)[-1].metadata["file_changes"]
            assert [f["filename"] for f in changes] == ["inventory.pptx", "restocking.pptx"]
            assert [Presentation(store.source_path(session.id, f["id"])).slides[0].shapes.title.text
                    for f in changes] == ["Inventory", "Restocking"]
            return
        if scenario in {"slides-ambiguous", "slides-no-delivery"}:
            assert events[-1]["type"] == "done" and not any(e.get("file_changes") for e in events)
            assert "The analysis file is ready." not in answer
            assert "未附" in answer
            return
        if slides and scenario != "slides-review-limit":
            assert "已附上" in answer
            assert "The analysis file is ready." not in answer
            if scenario == "slides-readback":
                assert "未完成渲染" in answer
            if scenario == "slides-timeout":
                assert "超时" in answer
            assert len([event for event in events if event["type"] == "file_output"]) == 1
        else:
            assert answer == "The analysis file is ready."
        if scenario == "csv":
            errors = [event["content"] for event in events
                      if event["type"] == "tool_result" and event["status"] == "error"]
            assert any(message.startswith("ValueError:") for message in errors)
            assert "Private runtime detail" not in response.text
        done = events[-1]
        assert done["type"] == "done"
        assert len(done["file_changes"]) == 1
        assert not runner.jobs
    saved = sessions.get_messages(session.id)[-1].metadata["file_changes"][0]
    assert done["file_changes"] == [saved]
    path = store.source_path(session.id, saved["id"])
    if slides:
        from pptx import Presentation

        assert saved["filename"] == "inventory.pptx"
        assert Presentation(path).slides[0].shapes.title.text == "Inventory"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://example.test") as client:
            history = await client.get(f"/sessions/{session.id}")
            assert history.json()["messages"][-1]["metadata"]["file_changes"] == [saved]
            downloaded = await client.get(f"/sessions/{session.id}/attachments/{saved['id']}/source")
            assert downloaded.status_code == 200 and downloaded.content == path.read_bytes()
    elif financial_model:
        from openpyxl import load_workbook

        assert saved["filename"] == "model.xlsx"
        with path.open("rb") as data:
            assert load_workbook(data).active["B2"].value == "=B1*2"
    else:
        assert path.read_text("utf-8-sig").splitlines() == ["total", "7"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "message"), [
    (None, "Provide non-empty Python code"),
    (" " * 40, "Provide non-empty Python code"),
    ("# " + "界" * 11000, "Split the script into smaller steps"),
], ids=["missing", "whitespace", "too-many-utf8-bytes"])
async def test_analysis_validation_explains_how_to_retry(tmp_path, code, message):
    from src.analysis_workspace.service import AnalysisTurn

    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    turn = AnalysisTurn(sessions, sessions.create_session().id)
    with pytest.raises(ValueError, match=message):
        await turn.run({"code": code}, None)
    assert turn.job is None


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_analysis_office_changes_require_a_new_review_before_publication(runner_socket, tmp_path, monkeypatch):
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.chat_attachments.store import for_sessions
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    evidence = EvidenceRegistry(sid)
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        turn = AnalysisTurn(sessions, sid)
        try:
            request = {"filenames": ["sample.xlsx"]}
            for value in [2, 4]:
                code = (
                    "from openpyxl import Workbook\n"
                    "book = Workbook()\n"
                    "book.active['A1'] = 'Amount'\n"
                    f"book.active['A2'] = {value}\n"
                    "book.save('sample.xlsx')"
                )
                assert (await turn.run({"code": code}, evidence))["returncode"] == 0
                review = await turn.publish(request, evidence, review_office=True)
                assert review["status"] == "review_required"
                assert review["review"][0]["sheets"][0]["sample"][1]["cells"] == [str(value)]
                assert not for_sessions(sessions).list(sid)
                request = {**request, "review_id": review["review_id"]}
            delivered = await turn.publish(request, evidence, review_office=True)
            assert delivered["files"][0]["filename"] == "sample.xlsx"
        finally:
            await turn.close()


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="an isolated runner image is required")
async def test_loaded_package_runs_in_read_only_tree(runner_socket, tmp_path, monkeypatch):
    from io import BytesIO
    from src.chatbox.citations import EvidenceRegistry
    from openpyxl import Workbook
    from src.agent_workspace.models import SkillDraft
    from src.agent_workspace.service import AgentRuntime
    from src.agent_workspace.store import WorkspaceStore
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.db.sessions import SessionStore
    from src.identity import get_actor

    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    sessions = SessionStore(str(tmp_path / "chats.db"))
    session = sessions.create_session()
    evidence = EvidenceRegistry(session.id)
    store = WorkspaceStore(tmp_path / "skills.db")
    template = BytesIO()
    workbook = Workbook()
    workbook.active["A1"] = 17
    workbook.save(template)
    template.seek(0)
    script = b"""
from pathlib import Path
from openpyxl import load_workbook
root = Path(__file__).parents[1]
book = load_workbook(root / "assets/layout.xlsx")
book.active["B1"] = int((root / "references/value.txt").read_text())
book.save("/work/result.xlsx")
"""
    skill = store.create_skill(get_actor(), SkillDraft.from_folder([
        ("SKILL.md", BytesIO(b"---\nname: sample\ndescription: Sample\n---\nBuild the file.")),
        ("scripts/build.py", BytesIO(script)), ("assets/layout.xlsx", template),
        ("references/value.txt", BytesIO(b"31")),
    ]))
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        runtime = AgentRuntime(store, get_actor())
        turn = AnalysisTurn(sessions, session.id)
        turn.runtime = runtime
        try:
            first = await turn.run({"code": "from pathlib import Path\nassert not Path('/inputs/skills').exists()"}, evidence)
            assert first["returncode"] == 0
            assert "scripts/build.py" in runtime.explicit_context([skill.id])
            code = f"""
import os, subprocess, sys
from openpyxl import load_workbook
path = '/inputs/skills/{skill.id}/scripts/build.py'
assert not os.access(path, os.W_OK)
subprocess.run([sys.executable, path], check=True)
assert list(load_workbook('result.xlsx').active.values)[0] == (17, 31)
"""
            result = await turn.run({"code": code}, evidence)
            assert result["returncode"] == 0, result
            assert result["files"] == ["result.xlsx"]
            store.set_skill_state(get_actor(), skill.id, False)
            with pytest.raises(PermissionError):
                await turn.run({"code": "print(1)"}, evidence)
        finally:
            await turn.close()
        assert not runner.jobs


@pytest.mark.asyncio
async def test_failed_cleanup_is_retried(monkeypatch):
    from src.analysis_workspace.runner import Job
    runner = Runner("docker", "image", "test", Limits())
    runner.jobs["example"] = Job("user", "container", 0)
    replies = iter([(1, b""), (0, b"container"), (0, b"")])

    async def command(*args):
        return next(replies)

    monkeypatch.setattr(runner, "command", command)
    await runner.close("example")
    assert "example" in runner.jobs
    await runner.reap()
    assert not runner.jobs


def test_workspace_capacity_and_renewal():
    from src.analysis_workspace.runner import Job, automatic_capacity
    assert automatic_capacity(18, 8 * 1024**3) == 4
    assert automatic_capacity(2, 2 * 1024**3) == 1
    job = Job("actor", "example", 110, hard_deadline=125)
    job.renew(105, 10)
    assert job.deadline == 115
    job.renew(114, 20)
    assert job.deadline == 125
    job.deadline = 0
    job.renew(120, 20)
    assert job.deadline == 0


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="worker image required")
async def test_office_render_and_safe_resume(runner_socket, tmp_path, monkeypatch):
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    evidence = EvidenceRegistry(sid)
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        first = AnalysisTurn(sessions, sid)
        result = await first.run({"code": """
import docx, pptx, pdfplumber, pypdfium2, xlsxwriter
document = docx.Document()
document.add_paragraph("Sample")
document.save("sample.docx")
deck = pptx.Presentation()
deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Sample"
deck.save("sample.pptx")
import subprocess
from pathlib import Path
subprocess.run(["libreoffice", "--headless", "--convert-to", "pdf", "sample.pptx"], check=True)
assert Path("sample.pdf").read_bytes().startswith(b"%PDF-")
state["counts"] = [5, 7]
"""}, evidence)
        assert result["returncode"] == 0, result
        for name in ("sample.docx", "sample.pptx"):
            review = await first.publish({"filenames": [name]}, evidence, review_office=True, visual=True)
            assert review["review"][0]["view"] == "rendered_pages"
            assert review["_preview_images"]
        await first.close()
        second = AnalysisTurn(sessions, sid)
        result = await second.run({"code": "assert sum(state['counts']) == 12"}, evidence)
        assert result["returncode"] == 0, result
        await second.close()
        other = AnalysisTurn(sessions, sessions.create_session().id)
        result = await other.run({"code": "assert state == {}"}, EvidenceRegistry(other.sid))
        assert result["returncode"] == 0
        await other.close()
        assert not runner.jobs


@pytest.mark.asyncio
async def test_queue_leaves_capacity_for_close():
    import asyncio

    runner = Runner("docker", "image", "test", Limits(concurrent=1))

    async def command(*args):
        return 0, b""

    runner.command = command
    job = await runner.start("one")
    task = asyncio.create_task(runner.start("two", wait=True))
    await asyncio.sleep(0)
    assert runner.waiting == 1
    with pytest.raises(ValueError, match="busy"):
        await runner.start("three", wait=True)
    await runner.close(job["id"])
    second = await asyncio.wait_for(task, 1)
    assert runner.waiting == 0
    await runner.close(second["id"])


def test_checkpoint_retention_and_isolation(tmp_path):
    from src.db.sessions import SessionStore

    store = SessionStore(str(tmp_path / "temporary.db"))
    sid = store.create_session().id
    for n in range(65):
        store.save_analysis_state(sid, "actor", str(n), {}, b'{"x":2}')
    assert store.analysis_state(sid, "actor", "0") is None
    assert store.analysis_state(sid, "actor", "64")
    assert store.analysis_state(sid, "another", "64") is None
    with store._get_conn() as conn:
        conn.execute("UPDATE analysis_states SET updated=0")
    assert store.analysis_state(sid, "actor", "64") is None
    store.reap_analysis_states()
    assert conn.execute("SELECT COUNT(*) FROM analysis_states").fetchone()[0] == 0
    store.save_analysis_state(sid, "actor", "model", {}, b'{"x":3}')
    store.delete_session(sid)
    assert store.analysis_state(sid, "actor", "model") is None


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SINKDUCE_TEST_ANALYSIS_IMAGE"), reason="requires the analysis image")
async def test_calc_review_recalculates_before_publish(runner_socket, tmp_path, monkeypatch):
    import asyncio
    import pdfplumber
    from src.analysis_workspace.runner import serve
    from src.analysis_workspace.service import AnalysisTurn
    from src.chat_attachments.store import for_sessions
    from src.chat_outputs.review import OfficeReview
    from src.chatbox.citations import EvidenceRegistry
    from src.db.sessions import SessionStore

    sessions = SessionStore(str(tmp_path / "sessions.db"))
    sid = sessions.create_session().id
    runner = await Runner.create(os.environ["SINKDUCE_TEST_ANALYSIS_IMAGE"], runner_socket)
    async with serve(runner_socket, runner):
        monkeypatch.setenv("SINKDUCE_ANALYSIS_SOCKET", str(runner_socket))
        evidence = EvidenceRegistry(sid)
        review = OfficeReview(sessions, None, sid, evidence)
        sheet = {"name": "Data", "rows": [["Units", "Factor", "Output"], [11, 0, None]],
                 "formulas": {"C2": "=A2/B2"}}
        draft, _ = await asyncio.to_thread(review.execute, {"format": "xlsx", "sheets": [sheet]})
        assert draft["review"]["blocking"]
        with pytest.raises(ValueError):
            review.execute({"action": "publish", "draft_id": draft["draft_id"]})
        revised, previews = await asyncio.to_thread(review.execute, {
            "action": "revise", "draft_id": draft["draft_id"], "sheets": [{**sheet, "formulas": {"C2": "=A2*7"}}]
        }, visual=True)
        assert previews and revised["review"]["print_preview"]["page_count"] == 1
        done, _ = review.execute({"action": "publish", "draft_id": revised["draft_id"]})
        path = for_sessions(sessions).source_path(sid, done["files"][0]["id"])
        with pdfplumber.open(path.parent / "pages.pdf") as doc:
            assert "77" in doc.pages[0].extract_text()
        assert not runner.jobs
        turn = AnalysisTurn(sessions, sid)
        try:
            await turn.run({"code": """
import xlsxwriter
with xlsxwriter.Workbook("example.xlsx") as book:
    sheet = book.add_worksheet()
    sheet.write("A1", 17)
    sheet.write_formula("A2", "=A1*3", None, 999)
"""}, evidence)
            result = await turn.publish({"filenames": ["example.xlsx"]}, evidence, review_office=True)
            assert "51" in result["review"][0]["print_preview"]["pages"][0]["text"]
        finally:
            await turn.close()
