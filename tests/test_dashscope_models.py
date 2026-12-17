from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from src.config import TranscriptionProviderConfig
from src.meeting.transcription import dashscope_file as batch, dashscope_realtime as live


FILE = "qwen-audio-3.1-asr-flash-filetrans"
STREAM = "qwen-audio-3.1-asr-flash-streaming"


def test_file_profile_and_legacy(monkeypatch):
    api = MagicMock()
    monkeypatch.setattr(batch.DashScopeFileTranscription, "_create_vocabulary", lambda *_: None)
    monkeypatch.setattr(batch, "Transcription", api)
    monkeypatch.setattr(batch.time, "sleep", lambda _: None)
    api.async_call.return_value.output = {"task_id": "task"}
    api.fetch.return_value.output = {"task_status": "SUCCEEDED", "results": [{"transcription_url": "unused"}]}
    for version in ("3.1", "3.0"):
        model = FILE.replace("3.1", version)
        provider = batch.DashScopeFileTranscription(TranscriptionProviderConfig(api_key="local", model=model, keep_dialect=True))
        provider._fetch_and_parse_segments = lambda _: [batch.TranscriptSegment(text="sample", start=0, end=1)]
        provider._transcribe_from_url("https://example.test/audio", ["zh", "en", "ko", "ja", "th"], [{"text": "garden"}])
        args = api.async_call.call_args.kwargs
        assert ("keep_dialect" in args) == (version == "3.1")
        assert args["model"] == model
        assert args["language_hints"] == ["zh", "en", "ko", "ja"]
        assert args["vocabulary"] == {"garden": 3} and args["diarization_enabled"]
        assert "semantic_punctuation_enabled" not in args and "vad_model" not in args
        assert api.fetch.call_args.kwargs["api_key"] == "local"


@pytest.mark.asyncio
async def test_live_profile(monkeypatch):
    recognition = MagicMock()
    monkeypatch.setattr(live.DashScopeRealtimeTranscription, "_create_vocabulary", lambda *_: None)
    monkeypatch.setattr(live, "Recognition", recognition)
    provider = live.DashScopeRealtimeTranscription(TranscriptionProviderConfig(api_key="local", model=STREAM, keep_dialect=True))
    events = []
    await provider.start(lambda *args: events.append(args), [{"text": "garden"}], ["en", "zh"])
    args = recognition.call_args.kwargs
    assert args["keep_dialect"] is True
    assert args["model"] == STREAM and args["api_key"] == "local"
    assert "semantic_punctuation_enabled" not in args and "diarization_enabled" not in args
    assert args["vocabulary"] == {"garden": 3}
    recognition.return_value.start.assert_called_once_with(language_hints=["en", "zh"])
    for final in (False, True):
        args["callback"].on_event(SimpleNamespace(output={"sentence": {
            "text": "hello", "begin_time": 0, "end_time": 400, "sentence_end": final,
        }}))
    assert [event[1] for event in events] == [False, True]


@pytest.mark.asyncio
async def test_model_discovery_filters_and_paginates(monkeypatch):
    from src.meeting.transcription import dashscope_models as catalog

    snapshot = "fun-asr-realtime-2026-02-28"
    pages = [[FILE, "qwen-audio-3.1-asr-flash-message", "fun-asr-flash-8k-realtime"],
             [snapshot, "qwen-next-asr", STREAM.replace("3.1", "3.0")]]
    def respond(request):
        assert request.url.host == "dashscope.aliyuncs.com"
        assert request.url.params["capabilities"] == "ASR"
        models = pages[int(request.url.params["page_no"]) - 1]
        return httpx.Response(200, json={"output": {"models": [{"model": m} for m in models], "total": 6}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        listed = await catalog.discover(client, "local")
    assert catalog.choices("realtime", listed) == [STREAM, "fun-asr-realtime", snapshot]
    assert catalog.choices("file", listed) == [FILE, "fun-asr"]
    assert live.resolve_realtime_model(snapshot) == snapshot
    assert live.resolve_realtime_model(STREAM.replace("3.1", "3.0")) != STREAM
    assert catalog.profile("file", STREAM) is None


@pytest.mark.asyncio
async def test_settings_catalog_scopes_stored_key_and_falls_back(monkeypatch):
    from src.api.routes import config as routes
    from src.api.schemas import DashScopeModelsRequest
    from src.meeting.transcription import dashscope_models as catalog

    saved = TranscriptionProviderConfig(id="a", adapter="dashscope_funasr", api_key="fixture", model=FILE)
    settings = SimpleNamespace(file_providers=[saved], realtime_providers=[])
    monkeypatch.setattr(routes, "get_config", lambda: SimpleNamespace(transcription=settings))
    calls = []

    async def lookup(client, key):
        calls.append(key)
        if key == "fixture":
            return {FILE, STREAM}
        raise httpx.ReadTimeout("private")

    monkeypatch.setattr(catalog, "discover", lookup)
    req = DashScopeModelsRequest(mode="file", api_key="****ture", provider_id="a")
    result = await routes.dashscope_models(req)
    assert result["status"] == "online" and "fixture" not in str(result)
    assert result["models"][0] == dict(id=FILE, listed=True, max_language_hints=4, instant_words=True, supports_keep_dialect=True)
    assert not any(item["id"] == STREAM for item in result["models"])
    req.mode = "realtime"
    assert (await routes.dashscope_models(req))["status"] == "builtin"
    assert calls == ["fixture"]
    req.api_key = "other"
    result = await routes.dashscope_models(req)
    assert result["status"] == "offline" and result["models"][0]["id"] == STREAM
    assert "private" not in str(result)


@pytest.mark.asyncio
async def test_bad_model_rejected_before_settings_change(monkeypatch):
    from fastapi import HTTPException
    from src.api.routes import config as routes

    saved = TranscriptionProviderConfig(id="a", adapter="dashscope_funasr", model=FILE)
    settings = SimpleNamespace(file_providers=[saved], realtime_providers=[])
    monkeypatch.setattr(routes, "get_config", lambda: SimpleNamespace(transcription=settings))
    monkeypatch.setattr(routes, "save_config", lambda _: pytest.fail("invalid settings persisted"))
    with pytest.raises(HTTPException) as err:
        await routes.update_file_transcription_provider("a", {"model": STREAM})
    assert err.value.status_code == 422 and saved.model == FILE
    with pytest.raises(HTTPException) as err:
        await routes.add_realtime_transcription_provider(
            TranscriptionProviderConfig(adapter="dashscope_funasr_realtime", model="unknown")
        )
    assert err.value.status_code == 422 and settings.realtime_providers == []
