# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import base64
import json
from copy import deepcopy

import pytest
from starlette.testclient import TestClient

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.server import create_app
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, LLMConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm.client import LLMCallResult


class StubLLM:
    def __init__(self):
        self.last_usage = {}
        self.last_ttft_ms = 4.0

    async def stream_fast_action(self, messages):
        self.last_usage = {"prompt_tokens": 500}
        yield 'click 300 400\ndone "clicked"\n'

    async def reflect_low_thinking(self, messages) -> LLMCallResult:
        return LLMCallResult(
            content=json.dumps({
                "task_completed": True,
                "should_continue": False,
                "next_action_plan": "",
                "reason": "Completed click",
                "confidence": 0.96,
            }),
            reasoning_content="ok",
            elapsed_ms=6.0,
            usage={"prompt_tokens": 600},
        )

    async def aclose(self):
        return None


def test_http_and_websocket_endpoints(tmp_path):
    rt = SkyDiveRuntime(
        AppConfig(vad=VADConfig(backend="energy")),
        llm=StubLLM(),
        asr=MockASR("Open settings"),
        history=HistoryStore(tmp_path, session_id="api-test"),
    )
    app = create_app(runtime=rt)
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200 and h.json()["model"] == "your-vision-model"
        assert type(h.json()["active_sessions"]) is int

        cfg_get = client.get("/v1/config")
        assert cfg_get.status_code == 200 and cfg_get.json()["model"] == "your-vision-model"
        # Flat shorthand (`url`, `model`, `token`, `asr_url`, `asr_model`)
        cfg_flat = client.post(
            "/v1/config",
            json={
                "url": "https://flat.example.com/v1",
                "model": "vision-model-v1",
                "token": "sk-flat-token",
                "asr_url": "https://asr.example.com/v1/audio/transcriptions",
                "asr_model": "asr-model-v1",
            },
        )
        assert cfg_flat.status_code == 200
        assert cfg_flat.json()["url"] == "https://flat.example.com/v1"
        assert cfg_flat.json()["model"] == "vision-model-v1"
        assert cfg_flat.json()["has_token"] is True
        assert cfg_flat.json()["asr"]["endpoint"] == "https://asr.example.com/v1/audio/transcriptions"
        # Nested format also works
        cfg_set = client.post(
            "/v1/config",
            json={
                "llm": {"base_url": "https://api.example.com/v1", "model": "vision-model-v2", "api_key": "sk-test"},
                "asr": {"endpoint": "https://asr2.example.com/v1/audio/transcriptions", "model": "asr-model-v2"},
            },
        )
        assert cfg_set.status_code == 200
        assert cfg_set.json()["llm"]["base_url"] == "https://api.example.com/v1"
        assert cfg_set.json()["llm"]["has_api_key"] is True
        assert cfg_set.json()["asr"]["endpoint"] == "https://asr2.example.com/v1/audio/transcriptions"

        img = base64.b64encode(b"\xff\xd8jpeg").decode("ascii")
        assert client.post("/v1/input/frame", json={"image_base64": img, "width": 896, "height": 560}).status_code == 200

        res = client.post("/v1/input/text", json={"text": "Click confirm", "wait": True})
        assert res.status_code == 200
        assert res.json()["status"] == "completed"

        hist = client.get("/v1/history")
        assert hist.status_code == 200 and "FAST_ACTION" in hist.text

        with client.websocket_connect("/v1/stream") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "text", "text": "Continue clicking"})
            types = []
            for _ in range(10):
                ev = ws.receive_json()
                types.append(ev["type"])
                if ev["type"] == "task.completed":
                    break
            assert "action.emit" in types
            assert "reflection.json" in types
            assert "task.completed" in types


def test_independent_llm_and_asr_api_keys(tmp_path, monkeypatch):
    import asyncio
    import httpx
    from skydive_agent.audio.asr import HttpFastASR
    from skydive_agent.llm.client import UnifiedDualModeLLM

    monkeypatch.setenv("SKYDIVE_LLM_API_KEY", "sk-env-llm-initial")
    monkeypatch.setenv("SKYDIVE_ASR_API_KEY", "sk-env-asr-initial")

    cfg = AppConfig(vad=VADConfig(backend="energy"))
    rt = SkyDiveRuntime(
        cfg,
        llm=StubLLM(),
        asr=MockASR("hi"),
        history=HistoryStore(tmp_path, session_id="keys-test"),
    )
    app = create_app(runtime=rt)
    with TestClient(app) as client:
        # Both start independent from their own env vars
        r0 = client.get("/v1/config").json()
        assert r0["llm"]["has_api_key"] is True and r0["asr"]["has_api_key"] is True
        assert rt.cfg.llm.api_key() == "sk-env-llm-initial"
        assert rt.cfg.asr.api_key() == "sk-env-asr-initial"

        # Update ONLY LLM key -> ASR key stays untouched
        r1 = client.post("/v1/config", json={"llm_api_key": "sk-vision-999"}).json()
        assert r1["llm"]["has_api_key"] is True and r1["asr"]["has_api_key"] is True
        assert rt.cfg.llm.api_key() == "sk-vision-999"
        assert rt.cfg.asr.api_key() == "sk-env-asr-initial"

        # Update ONLY ASR key -> LLM key stays untouched
        r2 = client.post("/v1/config", json={"asr_api_key": "sk-asr-777"}).json()
        assert r2["llm"]["has_api_key"] is True and r2["asr"]["has_api_key"] is True
        assert rt.cfg.llm.api_key() == "sk-vision-999"
        assert rt.cfg.asr.api_key() == "sk-asr-777"

        # Verify actual HTTP Authorization headers are completely independent
        seen_headers: dict[str, str | None] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/chat/completions"):
                seen_headers["llm"] = request.headers.get("authorization")
                return httpx.Response(200, json={"choices": [{"message": {"content": '{"task_completed":true,"should_continue":false,"next_action_plan":""}'}}]})
            if request.url.path.endswith("/audio/transcriptions"):
                seen_headers["asr"] = request.headers.get("authorization")
                return httpx.Response(200, json={"text": "hello"})
            return httpx.Response(404)

        async def _verify_headers() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
                llm_c = UnifiedDualModeLLM(rt.cfg.llm, http_client=hc)
                asr_c = HttpFastASR(rt.cfg.asr, http_client=hc)
                await llm_c.reflect_low_thinking([{"role": "user", "content": "ok"}])
                ev = await asr_c.transcribe(b"\x00\x00" * 160, 16000)
                assert ev.text == "hello"

        asyncio.run(_verify_headers())
        assert seen_headers["llm"] == "Bearer sk-vision-999"
        assert seen_headers["asr"] == "Bearer sk-asr-777"

        # Clear ONLY ASR key -> LLM key remains intact, ASR key is cleared even with env var present
        r3 = client.post("/v1/config", json={"asr": {"api_key": ""}}).json()
        assert r3["llm"]["has_api_key"] is True and r3["asr"]["has_api_key"] is False
        assert r3["has_token"] is True and r3["asr_has_token"] is False
        assert rt.cfg.llm.api_key() == "sk-vision-999"
        assert rt.cfg.asr.api_key() is None

        # Clear ONLY LLM key -> both cleared
        r4 = client.post("/v1/config", json={"llm": {"api_key": ""}}).json()
        assert r4["llm"]["has_api_key"] is False and r4["asr"]["has_api_key"] is False
        assert rt.cfg.llm.api_key() is None


def test_api_keys_follow_endpoint_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYDIVE_LLM_API_KEY", "sk-env-llm")
    monkeypatch.setenv("SKYDIVE_ASR_API_KEY", "sk-env-asr")
    cfg = AppConfig(vad=VADConfig(backend="energy"))

    llm = StubLLM()
    llm.cfg = deepcopy(cfg.llm)
    rt = SkyDiveRuntime(
        cfg,
        llm=llm,
        asr=MockASR("hi"),
        history=HistoryStore(tmp_path, session_id="endpoint-keys"),
    )
    with TestClient(create_app(runtime=rt)) as client:
        changed = client.post(
            "/v1/config",
            json={
                "llm": {"base_url": "https://new-llm.example/v1", "model": "vision", "dialect": "openai"},
                "asr": {"endpoint": "https://new-asr.example/v1/transcriptions"},
            },
        ).json()
        assert changed["llm"]["has_api_key"] is False
        assert changed["asr"]["has_api_key"] is False
        assert rt.cfg.llm.api_key() is None and rt.cfg.asr.api_key() is None
        assert rt.llm.cfg.base_url == rt.cfg.llm.base_url == "https://new-llm.example/v1"
        assert rt.llm.cfg.model == "vision" and rt.llm.cfg.dialect == "openai"

        reused = client.post(
            "/v1/config",
            json={
                "llm": {"base_url": "https://new-llm.example/v1/", "api_key": "sk-new-llm"},
                "asr": {"endpoint": "https://new-asr.example/v1/transcriptions/", "api_key": "sk-new-asr"},
            },
        ).json()
        assert reused["llm"]["has_api_key"] is True and reused["asr"]["has_api_key"] is True

        same = client.post(
            "/v1/config",
            json={"llm": {"base_url": "https://new-llm.example/v1", "model": "vision-2"}},
        ).json()
        assert same["llm"]["has_api_key"] is True and rt.cfg.llm.api_key() == "sk-new-llm"
        assert rt.llm.cfg.model == "vision-2" and rt.llm.cfg.api_key() == "sk-new-llm"

        switched = client.post(
            "/v1/config",
            json={"llm": {"base_url": "https://new-llm.example/v1", "model": "gpt-4o-realtime-preview", "dialect": "deepseek"}},
        ).json()
        assert switched["llm"]["has_api_key"] is False
        assert switched["llm"]["realtime_provider"] == "openai_realtime"
        assert rt.cfg.llm.api_key() is None and rt.llm.cfg.api_key() is None


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"base_url": LLMConfig.base_url + "/"}, "sk-bound-env"),
        ({"base_url": "http://127.0.0.1:8002/v1"}, None),
        ({"base_url": "http://127.0.0.1:8000/other"}, None),
        ({"base_url": "http://localhost:8000/v1"}, None),
        ({"base_url": LLMConfig.base_url, "dialect": "openai_realtime"}, None),
        ({"base_url": "https://remote.example/v1"}, None),
        ({"base_url": LLMConfig.base_url, "api_key": ""}, None),
        ({"base_url": "https://remote.example/v1", "api_key": "sk-explicit"}, "sk-explicit"),
    ],
)
def test_first_llm_endpoint_binds_only_same_protocol_default(tmp_path, monkeypatch, settings, expected):
    monkeypatch.setenv("MS_TEST_INITIAL_LLM_KEY", "sk-bound-env")
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.llm.base_url = ""
    cfg.llm.api_key_env = "MS_TEST_INITIAL_LLM_KEY"
    llm = StubLLM()
    llm.cfg = deepcopy(cfg.llm)
    rt = SkyDiveRuntime(
        cfg, llm=llm, asr=MockASR("hi"), history=HistoryStore(tmp_path, session_id="first-endpoint")
    )
    with TestClient(create_app(runtime=rt)) as client:
        response = client.post("/v1/config", json={"llm": settings})
        assert response.status_code == 200
        assert response.json()["llm"]["has_api_key"] is bool(expected)
        assert rt.cfg.llm.api_key() == expected
        assert rt.llm.cfg.api_key() == expected


def test_realtime_config_updates_validate_before_mutation(tmp_path):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.llm.api_key_value = "synthetic-original"
    rt = SkyDiveRuntime(
        cfg, llm=StubLLM(), asr=MockASR("hi"), history=HistoryStore(tmp_path, session_id="validate-realtime")
    )
    with TestClient(create_app(runtime=rt)) as client:
        before = deepcopy(cfg)
        for change in (
            {"llm": {"dialect": "gemini_live"}},  # Incompatible with the current local HTTP URL.
            {"model": "gemini-4-live", "url": "https://vendor.example/v1"},
            {"dialect": "openai_realtime", "url": "ws://vendor.example:invalid"},
            {"dialect": "openai_realtime", "url": "wss://:sample@vendor.example/v1/realtime"},
            {"base_url": "https://user@vendor.example/v1"},
            {"base_url": "https://vendor.example/v1#fragment"},
            {"llm": {"model": "   "}},
            {"llm": {"base_url": "ftp://vendor.example/v1"}},
            {"llm": {"base_url": "http://vendor.example/v1"}},
            {"llm": {"base_url": "   "}},
            {"base_url": None},
            {"url": ""},
        ):
            payload = {**change, "token": "synthetic-rejected", "virtual_cursor": False, "asr_model": "rejected"}
            response = client.post("/v1/config", json=payload)
            assert response.status_code == 400
            assert cfg == before


def test_config_capture_quality_sync_and_clamping(tmp_path):
    """Issue #20 Req 1: /v1/config exposes and safely clamps watch_max_edge & jpeg_quality."""
    cfg = AppConfig()
    cfg.context.runs_dir = str(tmp_path)
    rt = SkyDiveRuntime(cfg, llm=StubLLM(), asr=MockASR("hi"), history=HistoryStore(tmp_path, session_id="cap"))
    app = create_app(runtime=rt)

    with TestClient(app) as client:
        c0 = client.get("/v1/config").json()
        assert c0["capture"]["max_edge"] == cfg.agent.watch_max_edge
        assert c0["capture"]["jpeg_quality"] == cfg.agent.jpeg_quality

        c1 = client.post("/v1/config", json={"capture": {"max_edge": 1920, "jpeg_quality": 82}}).json()
        assert c1["capture"] == {"max_edge": 1920, "jpeg_quality": 82}
        assert rt.cfg.agent.watch_max_edge == 1920
        assert rt.cfg.agent.jpeg_quality == 82

        # Out-of-bounds values must clamp safely to [640..3840] and [30..95]
        c2 = client.post("/v1/config", json={"watch_max_edge": 99999, "jpeg_quality": 10}).json()
        assert c2["capture"] == {"max_edge": 3840, "jpeg_quality": 30}

