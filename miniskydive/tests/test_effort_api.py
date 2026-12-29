from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.server import create_app
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm import responses_bridge
from skydive_agent.llm.client import UnifiedDualModeLLM

BRIDGE = responses_bridge.BASE
GPT = responses_bridge.GPT
DEEPSEEK = responses_bridge.DEEPSEEK
_HTML = Path(__file__).resolve().parents[1] / "src/skydive_agent/api/effort.html"


class _NoopExecutor:
    async def execute(self, command, frame):
        raise AssertionError(f"unexpected desktop action: {command}")


def _runtime(tmp_path, *, model=GPT, prefs=None, session="effort-test"):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.llm.base_url = BRIDGE
    cfg.llm.model = model
    cfg.llm.bridge_preferences_file = str(prefs or tmp_path / "effort.json")
    cfg.agent.auto_capture_screen = False
    rt = SkyDiveRuntime(
        cfg,
        asr=MockASR("test"),
        executor=_NoopExecutor(),
        history=HistoryStore(cfg.context.runs_dir, session_id=session),
    )
    return cfg, rt


def _assert_chinese_error(response):
    assert response.status_code == 400
    message = response.json()["error"]
    assert isinstance(message, str) and message
    assert any("\u4e00" <= ch <= "\u9fff" for ch in message)


def test_effort_routes_validate_input_persist_and_set_no_store(tmp_path):
    cfg, rt = _runtime(tmp_path)
    prefs = Path(cfg.llm.bridge_preferences_file)
    app = create_app(runtime=rt)
    with TestClient(app) as client:
        initial = client.get("/v1/effort")
        assert client.post("/v1/effort", json={"model": GPT, "effort": "high"},
                           headers={"origin":"https://example.com"}).status_code == 403
        assert initial.status_code == 200
        assert initial.headers["cache-control"] == "no-store"
        assert initial.json()["active_model"] == GPT
        assert [m["effort"] for m in initial.json()["models"]] == ["low", "low"]

        page = client.get("/effort")
        assert page.status_code == 200
        assert page.text == _HTML.read_text(encoding="utf-8")
        assert page.headers["cache-control"] == "no-store"
        assert "推理强度" in page.text

        bad_requests = [
            client.post("/v1/effort", content=json.dumps({"model": GPT, "effort": "high"}), headers={"Content-Type": "text/plain"}),
            client.post("/v1/effort", content="{", headers={"Content-Type": "application/json"}),
            client.post("/v1/effort", json=[GPT, "high"]),
            client.post("/v1/effort", json={"model": GPT}),
            client.post("/v1/effort", json={"model": GPT, "effort": "high", "extra": True}),
            client.post("/v1/effort", json={"model": GPT, "effort": 3}),
            client.post("/v1/effort", json={"model": "unknown-model", "effort": "high"}),
            client.post("/v1/effort", json={"model": DEEPSEEK, "effort": "medium"}),
        ]
        for response in bad_requests:
            _assert_chinese_error(response)
            assert response.headers["cache-control"] == "no-store"

        raw_ok = client.post(
            "/v1/effort",
            content=json.dumps({"model": GPT, "effort": "medium"}),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        assert raw_ok.status_code == 200
        assert raw_ok.headers["cache-control"] == "no-store"
        assert raw_ok.json()["models"][0]["effort"] == "medium"
        assert client.get("/v1/config").json()["llm"]["bridge_effort"] == "medium"

        deepseek = client.post("/v1/effort", json={"model": DEEPSEEK, "effort": "max"})
        assert deepseek.status_code == 200
        assert deepseek.json()["models"][1]["effort"] == "max"
        assert json.loads(prefs.read_text()) == {GPT: "medium", DEEPSEEK: "max"}

    # A later app creation reads the saved preferences and applies them before serving.
    cfg2, rt2 = _runtime(tmp_path, model=DEEPSEEK, session="effort-reopened")
    assert cfg2.llm.bridge_effort == "low"
    app2 = create_app(runtime=rt2)
    assert cfg2.llm.bridge_effort == "max"
    assert rt2.cfg.llm.bridge_effort == "max"
    assert rt2.llm.cfg.bridge_effort == "max"
    with TestClient(app2) as client:
        state = client.get("/v1/effort").json()
        assert state["active_model"] == DEEPSEEK
        assert [m["effort"] for m in state["models"]] == ["medium", "max"]
        assert client.get("/v1/config").json()["llm"]["bridge_effort"] == "max"


def test_effort_routes_reject_non_loopback(tmp_path):
    _, rt = _runtime(tmp_path, session="effort-loopback")
    app = create_app(runtime=rt)

    async def probe():
        transport = httpx.ASGITransport(app=app, client=("203.0.113.9", 43210))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            page_res = await client.get("/effort")
            get_res = await client.get("/v1/effort")
            post_res = await client.post("/v1/effort", json={"model": GPT, "effort": "high"})
            return page_res, get_res, post_res

    with TestClient(app):
        page_res, get_res, post_res = asyncio.run(probe())
    assert page_res.status_code == 403
    assert page_res.headers["cache-control"] == "no-store"
    assert get_res.status_code == 403
    assert get_res.headers["cache-control"] == "no-store"
    assert get_res.json()["error"]
    assert post_res.status_code == 403
    assert post_res.json()["error"]


def test_websocket_slash_commands_apply_everywhere_without_starting_tasks(tmp_path, monkeypatch):
    _, rt = _runtime(tmp_path, session="effort-ws-base")
    app = create_app(runtime=rt)
    with TestClient(app) as client:
        saved = client.post("/v1/effort", json={"model": GPT, "effort": "high"})
        assert saved.status_code == 200
        api_rt = app.state.sessions.get("api-sibling")
        assert api_rt is not rt
        assert api_rt.llm.cfg is not api_rt.cfg.llm
        assert api_rt.cfg.llm.bridge_effort == "high"
        assert api_rt.llm.cfg.bridge_effort == "high"

        with client.websocket_connect("/v1/session") as ws:
            ws.send_json({"type": "session.create", "data": {"mode": "dry-run", "live": False}})
            assert ws.receive_json()["type"] == "session.created"
            assert ws.receive_json()["type"] == "computer.label.updated"
            sess = next(iter(app.state.sessions._app_sessions.values()))
            assert sess.runtime.cfg.llm.bridge_effort == "high"
            assert sess.runtime.llm.cfg.bridge_effort == "high"
            assert sess.runtime.llm.cfg is not sess.runtime.cfg.llm

            submitted, started = [], []

            async def record_submit(text, *, source="text", wait=True):
                submitted.append((text, source))
                return {"status": "started"}

            async def record_start(text, *, source):
                started.append((text, source))

            monkeypatch.setattr(sess.runtime, "submit_text", record_submit)
            monkeypatch.setattr(sess, "_start_task", record_start)

            # An active task must not be stopped or replaced by a slash preference command.
            sess.runtime._state = "running"
            ws.send_json({"type": "input.text.append", "data": {"text": "/think"}})
            reply = ws.receive_json()
            assert reply["type"] == "say" and "当前" in reply["data"]["text"]
            assert sess.runtime._state == "running"
            sess.runtime._state = "idle"

            # Unknown slash-like text stays ordinary input; /effort high changes GPT only.
            ws.send_json({"type": "input.text.append", "data": {"text": "/highway"}})
            ws.send_json({"type": "input.text.append", "data": {"text": "/effort high"}})
            reply = ws.receive_json()
            assert reply["type"] == "say" and "high" in reply["data"]["text"]
            assert started == [("/highway", "text")]
            assert submitted == []
            assert sess.runtime._tasks_processed == 0

            for command, expected in (
                ("/fast", "low"),
                ("/low", "low"),
                ("/medium", "medium"),
                ("/max", "xhigh"),
                ("/xhigh", "xhigh"),
                ("/default", "default"),
                ("/high", "high"),
            ):
                ws.send_json({"type": "input.text.append", "data": {"text": command}})
                reply = ws.receive_json()
                assert reply["type"] == "say"
                assert sess.runtime.cfg.llm.bridge_effort == expected
                assert api_rt.cfg.llm.bridge_effort == expected
                assert rt.llm.cfg.bridge_effort == expected

            ws.send_json({"type": "input.text.append", "data": {"text": "/effort"}})
            reply = ws.receive_json()
            assert reply["type"] == "say" and "当前：高" in reply["data"]["text"]
            assert submitted == [] and started == [("/highway", "text")]

            # Switching model applies that model's independent saved effort everywhere.
            switched = client.post("/v1/config", json={"llm": {"model": DEEPSEEK}})
            assert switched.status_code == 200
            assert switched.json()["llm"]["bridge_effort"] == "low"
            for runtime in (rt, api_rt, sess.runtime):
                assert runtime.cfg.llm.model == DEEPSEEK
                assert runtime.cfg.llm.bridge_effort == "low"
            assert sess.runtime.llm.cfg.bridge_effort == "low"

            ws.send_json({"type": "input.text.append", "data": {"text": "/max"}})
            reply = ws.receive_json()
            assert reply["type"] == "say" and "已设为最高" in reply["data"]["text"]
            assert client.get("/v1/config").json()["llm"]["bridge_effort"] == "max"

            ws.send_json({"type": "input.text.append", "data": {"text": "/medium"}})
            reply = ws.receive_json()
            assert reply["type"] == "say" and "可选" in reply["data"]["text"]
            assert sess.runtime.cfg.llm.bridge_effort == "max"
            assert json.loads(Path(rt.cfg.llm.bridge_preferences_file).read_text())[DEEPSEEK] == "max"

            # Switching back restores GPT's independent value.
            switched = client.post("/v1/config", json={"llm": {"model": GPT}})
            assert switched.json()["llm"]["bridge_effort"] == "high"
            assert rt.cfg.llm.bridge_effort == "high"
            assert rt.llm.cfg.bridge_effort == "high"


def test_bridge_payloads_use_saved_effort(tmp_path, monkeypatch):
    _, rt = _runtime(tmp_path, session="effort-payload")
    app = create_app(runtime=rt)
    seen: list[dict] = []
    monkeypatch.setattr(responses_bridge, "_authorization", lambda: "Bearer test-only")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        assert request.headers["authorization"] == "Bearer test-only"
        seen.append(json.loads(request.content))
        body = (
            'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            'data: {"type":"response.completed","response":{"usage":{"input_tokens":3,"output_tokens":1}}}\n\n'
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    async def send_both(cfg):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            llm = UnifiedDualModeLLM(cfg, http_client=client)
            messages = [{"role": "user", "content": "hi"}]
            chunks = [chunk async for chunk in llm.stream_fast_action(messages)]
            assert "".join(chunks) == "ok"
            assert (await llm.reflect_low_thinking(messages)).content == "ok"

    cases = [
        (GPT, "low"), (GPT, "medium"), (GPT, "high"), (GPT, "xhigh"), (GPT, "default"),
        (DEEPSEEK, "low"), (DEEPSEEK, "high"), (DEEPSEEK, "max"), (DEEPSEEK, "default"),
    ]
    with TestClient(app) as client:
        api_rt = app.state.sessions.get("payload-sibling")
        active = GPT
        for model, effort in cases:
            if model != active:
                client.post("/v1/config", json={"llm": {"model": model}})
                active = model
            response = client.post("/v1/effort", json={"model": model, "effort": effort})
            assert response.status_code == 200
            assert api_rt.cfg.llm.bridge_effort == effort
            seen.clear()
            asyncio.run(send_both(api_rt.llm.cfg))
            assert len(seen) == 2
            if model == DEEPSEEK:
                # A real simulator frame required 2,180 tokens at low before the first click.
                assert min(p["max_output_tokens"] for p in seen) > 2180
            assert "text" not in seen[0] and seen[1]["text"]["format"]["type"] == "json_object"
            for payload in seen:
                assert payload["model"] == model
                if effort == "default":
                    assert "reasoning" not in payload
                else:
                    assert payload["reasoning"] == {"effort": effort}

        rejected = client.post("/v1/effort", json={"model": DEEPSEEK, "effort": "medium"})
        _assert_chinese_error(rejected)
        assert client.get("/v1/effort").json()["models"][1]["effort"] == "default"


def test_speed_is_session_local_and_reports_completed_route(tmp_path, monkeypatch):
    _, rt = _runtime(tmp_path)
    app = create_app(runtime=rt)
    seen = []
    missing_completion = False
    monkeypatch.setattr(responses_bridge, "_authorization", lambda: "Bearer test-only")

    def handler(request):
        seen.append(json.loads(request.content))
        if missing_completion:
            return httpx.Response(200, text=(
                'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
                'data: [DONE]\n\n'
            ))
        completed = {"model": DEEPSEEK, "service_tier": "bad tier", "reasoning": {"effort": "low"}}
        if seen[-1]["model"] == GPT and "text" not in seen[-1]:
            completed = {"model": GPT, "reasoning": {"effort": "high"}, "service_tier": "default"}
        return httpx.Response(200, text=(
            'data: {"type":"response.created","response":{"service_tier":"priority"}}\n\n'
            'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            'data: ' + json.dumps({"type": "response.completed", "response": completed}) + '\n\n'
        ))

    async def request_pair(llm):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            monkeypatch.setattr(llm, "_client", http)
            messages = [{"role": "user", "content": "test"}]
            if missing_completion:
                with pytest.raises(RuntimeError, match="缺少完成事件"):
                    _ = [s async for s in llm.stream_fast_action(messages)]
                return
            assert [s async for s in llm.stream_fast_action(messages)] == ["ok"]
            assert llm.last_usage["response_effort"] == llm.cfg.bridge_effort
            return (await llm.reflect_low_thinking(messages)).usage

    with TestClient(app) as client, client.websocket_connect("/v1/session") as ws:
        ws.send_json({"type": "session.create", "data": {"mode": "dry-run", "live": False}})
        assert ws.receive_json()["type"] == "session.created"
        assert ws.receive_json()["type"] == "computer.label.updated"
        session = next(iter(app.state.sessions._app_sessions.values()))

        def ask(text):
            ws.send_json({"type": "input.text.append", "data": {"text": text}})
            event = ws.receive_json()
            assert event["type"] == "say"
            return event["data"]["text"]

        assert "不改变服务档" in ask("/fast")
        ask("/high")
        saved = Path(rt.cfg.llm.bridge_preferences_file).read_bytes()
        assert "priority" in ask("/speed fast")
        assert "未确认" in ask("/speed")
        assert "Ultrafast" in ask("/ultrafast")
        assert "分流" in ask("/deep on")
        assert "分流" in ask("/deep off")
        assert session.runtime._tasks_processed == 0
        usage = asyncio.run(request_pair(session.runtime.llm))
        assert usage["requested_service_tier"] == "priority"
        assert usage["response_model"] == DEEPSEEK and "response_service_tier" not in usage
        assert all(p["service_tier"] == "priority" and p["reasoning"]["effort"] == "high" for p in seen)
        status = ask("/speed")
        assert f"动作：{GPT} · 服务档 default" in status
        assert f"复核：{DEEPSEEK} · 服务档 未确认" in status
        seen.clear()
        asyncio.run(request_pair(app.state.sessions.get("sibling").llm))
        client.post("/v1/config", json={"llm": {"model": DEEPSEEK}})
        assert "只适用" in ask("/speed fast")
        other = asyncio.run(request_pair(session.runtime.llm))
        assert other["response_model"] == DEEPSEEK and "response_service_tier" not in other
        client.post("/v1/config", json={"llm": {"model": GPT}})
        assert "不指定" in ask("/speed default")
        asyncio.run(request_pair(session.runtime.llm))
        missing_completion = True
        asyncio.run(request_pair(session.runtime.llm))
        status = ask("/speed")
        assert "动作：未确认" in status and f"复核：{DEEPSEEK}" in status
        assert all("service_tier" not in p for p in seen)
        assert Path(rt.cfg.llm.bridge_preferences_file).read_bytes() == saved


def test_non_app_inputs_cannot_execute_model_commands(tmp_path):
    _, rt = _runtime(tmp_path)
    with TestClient(create_app(runtime=rt)) as client:
        _assert_chinese_error(client.post("/v1/input/text", json={"text": "/deep on"}))
        with client.websocket_connect("/v1/stream") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "text", "text": "/ultrafast"})
            assert ws.receive_json()["type"] == "error"
        assert rt._tasks_processed == 0


def test_image_limit_keeps_last_burst_and_does_not_discard_memory():
    def images(*ids):
        return {"role":"user", "content":[
            {"type":"image_url", "image_url":{"url": f"data:image/jpeg;base64,{i}"}} for i in ids
        ]}
    history = [images(1), images(2), images(3, 4, 5), {"role":"user", "content":"what changed?"}]
    def sent(limit):
        payload = responses_bridge.convert(history, image_limit=limit)
        return [p["image_url"].split(",")[1] for msg in payload if isinstance(msg["content"], list)
                for p in msg["content"] if p["type"] == "input_image"]
    assert sent(2) == ["3","4","5"]
    assert sent(4) == ["2","3","4","5"]
    assert sent(None) == ["1","2","3","4","5"]
    history.append(images(6))
    assert sent(2) == ["5","6"]
