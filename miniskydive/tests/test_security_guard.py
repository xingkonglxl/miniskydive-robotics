"""The local brain API must refuse requests a browser page can send cross-site."""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.server import create_app
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, ServerConfig, VADConfig, load_config
from skydive_agent.context.history_store import HistoryStore

BRAIN = "http://127.0.0.1:8790"
WS_SESSION = "ws://127.0.0.1:8790/v1/session"
EVIL = "https://evil.example"
CREATE = {"type": "session.create", "data": {"mode": "dry-run", "modes": ["dry-run"]}}


class CountingLLM:
    def __init__(self):
        self.calls = 0
        self.last_usage = {}
        self.last_ttft_ms = 1.0

    async def stream_fast_action(self, messages):
        self.calls += 1
        yield 'done "ok"\n'

    async def reflect_low_thinking(self, messages):
        self.calls += 1
        raise RuntimeError("not used")

    async def aclose(self):
        return None


def _app(tmp_path, cfg: AppConfig | None = None, *, force_dry_run: bool = False):
    cfg = cfg or AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    llm = CountingLLM()
    rt = SkyDiveRuntime(
        cfg, llm=llm, asr=MockASR("x"), history=HistoryStore(tmp_path, session_id="sec")
    )
    return create_app(runtime=rt, force_dry_run=force_dry_run), llm


def _llm_cfg(client: TestClient) -> dict:
    return client.get("/v1/config").json()["llm"]


@pytest.mark.parametrize(
    ("force_dry_run", "payload", "expected"),
    [
        (True, {"mode": "drive", "modes": ["drive"], "drive_consent": True}, "dry-run"),
        (False, {"drive_consent": True}, "dry-run"),
        (False, {"mode": "drive", "modes": ["drive"], "drive_consent": False}, "dry-run"),
        (False, {"mode": "drive", "modes": ["dry-run"], "drive_consent": True}, "dry-run"),
        (False, {"mode": "background", "modes": ["background"], "drive_consent": True}, "dry-run"),
        (False, {"mode": "drive", "modes": ["drive"], "drive_consent": True}, "drive"),
        (False, {"mode": "drive", "drive_consent": True}, "drive"),
    ],
)
def test_session_mode_requires_explicit_negotiation_and_revocation_is_one_way(
    tmp_path, force_dry_run, payload, expected
):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        agent=AgentConfig(dry_run=False, allow_slow_bash=True),
    )
    app, _ = _app(tmp_path, cfg, force_dry_run=force_dry_run)
    with TestClient(app, base_url=BRAIN) as client:
        with client.websocket_connect(WS_SESSION) as ws:
            ws.send_json({"type": "session.create", "data": payload})
            created = ws.receive_json()
            assert created["type"] == "session.created"
            assert created["data"]["mode"] == expected
            assert created["data"]["drive_locked"] is force_dry_run
            session, = app.state.sessions._app_sessions.values()
            assert session.mode == expected
            assert session.runtime.cfg.agent.dry_run is (expected == "dry-run")
            assert session.runtime.cfg.agent.allow_slow_bash is (expected == "drive")

            # client.state may revoke consent but must never upgrade a dry-run session.
            ws.send_json({
                "type": "client.state",
                "data": {"drive_consent": expected == "dry-run"},
            })
            ws.send_json({"type": "live.stop", "data": {}})
            while ws.receive_json()["type"] != "live.state":
                pass
            assert session.mode == "dry-run"
            assert session.runtime.cfg.agent.dry_run is True
            assert session.runtime.cfg.agent.allow_slow_bash is False


def test_drive_does_not_enable_shell_by_default(tmp_path):
    cfg = load_config(None)
    cfg.vad.backend = "energy"
    cfg.agent.dry_run = False
    assert cfg.agent.allow_slow_bash is False
    app, _ = _app(tmp_path, cfg)
    with TestClient(app, base_url=BRAIN) as client:
        with client.websocket_connect(WS_SESSION) as ws:
            ws.send_json({"type": "session.create", "data": {"mode": "drive", "drive_consent": True}})
            assert ws.receive_json()["data"]["mode"] == "drive"
            session, = app.state.sessions._app_sessions.values()
            assert session.runtime.cfg.agent.allow_slow_bash is False


def test_cross_site_config_post_is_refused(tmp_path):
    app, _ = _app(tmp_path)
    with TestClient(app, base_url=BRAIN) as c:
        before = _llm_cfg(c)
        body = json.dumps(
            {
                "llm": {
                    "base_url": "http://attacker.example/v1",
                    "model": "attacker-model",
                }
            }
        )
        for origin in (EVIL, "http://127.0.0.1:5555", "http://localhost:8790", "null"):
            r = c.post(
                "/v1/config",
                content=body,
                headers={"Origin": origin, "Content-Type": "text/plain"},
            )
            assert r.status_code == 403, origin
        r = c.post(
            "/v1/config",
            content=body,
            headers={"Sec-Fetch-Site": "cross-site", "Content-Type": "text/plain"},
        )
        assert r.status_code == 403
        assert _llm_cfg(c) == before


def test_cross_site_commands_and_shutdown_are_refused(tmp_path):
    app, llm = _app(tmp_path)
    with TestClient(app, base_url=BRAIN) as c:
        assert (
            c.post(
                "/v1/input/text",
                json={"text": "rm -rf ~", "wait": True},
                headers={"Origin": EVIL},
            ).status_code
            == 403
        )
        assert c.post("/v1/shutdown", headers={"Origin": EVIL}).status_code == 403
        assert c.post("/v1/context/clear", headers={"Origin": EVIL}).status_code == 403
        assert c.get("/health").status_code == 200
    assert llm.calls == 0


@pytest.mark.parametrize("path", ["/v1/session", "/v1/stream"])
def test_cross_site_websocket_is_refused(tmp_path, path):
    app, llm = _app(tmp_path)
    with TestClient(app, base_url=BRAIN) as c:
        for origin in (EVIL, "http://127.0.0.1:5555", "null"):
            with pytest.raises(WebSocketDisconnect) as exc:
                with c.websocket_connect(
                    "ws://127.0.0.1:8790" + path, headers={"origin": origin}
                ) as ws:
                    ws.send_json(CREATE)
            assert exc.value.code == 1008
        assert c.get("/health").json()["active_sessions"] == 1
    assert llm.calls == 0


def test_dns_rebinding_host_is_refused(tmp_path):
    app, _ = _app(tmp_path)
    with TestClient(app, base_url="http://rebind.attacker.example:8790") as c:
        r = c.get("/v1/config")
        assert r.status_code == 403 and "llm" not in r.json()
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(
                "ws://rebind.attacker.example:8790/v1/session"
            ) as ws:
                ws.send_json(CREATE)


def test_cross_site_subresource_get_is_refused_but_navigation_works(tmp_path):
    app, _ = _app(tmp_path)
    with TestClient(app, base_url=BRAIN) as c:
        img = {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Dest": "image",
        }
        assert c.get("/v1/device/screenshot.jpg", headers=img).status_code == 403
        assert (
            c.get(
                "/v1/history",
                headers={"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors"},
            ).status_code
            == 403
        )
        nav = {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
        }
        assert c.get("/console", headers=nav).status_code == 200


def test_native_clients_and_own_console_still_work(tmp_path):
    app, _ = _app(tmp_path)
    with TestClient(app, base_url=BRAIN) as c:
        assert (
            c.post("/v1/config", json={"llm": {"model": "native"}}).status_code == 200
        )
        assert _llm_cfg(c)["model"] == "native"
        with c.websocket_connect(WS_SESSION) as ws:
            ws.send_json(CREATE)
            assert ws.receive_json()["type"] == "session.created"
        same = {"Origin": BRAIN, "Sec-Fetch-Site": "same-origin"}
        assert (
            c.post(
                "/v1/config", json={"llm": {"model": "console"}}, headers=same
            ).status_code
            == 200
        )
        assert _llm_cfg(c)["model"] == "console"
        with c.websocket_connect(WS_SESSION, headers={"origin": BRAIN}) as ws:
            ws.send_json(CREATE)
            assert ws.receive_json()["type"] == "session.created"
        assert (
            c.get(
                "/console",
                headers={"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"},
            ).status_code
            == 200
        )
    for base, host_header in (
        ("http://localhost:8790", "localhost:8790"),
        ("http://[::1]:8790", "[::1]:8790"),
        ("http://127.0.0.2:8790", "127.0.0.2:8790"),
    ):
        app, _ = _app(tmp_path)
        with TestClient(app, base_url="http://127.0.0.1:8790") as c:
            assert c.get("/health", headers={"Host": host_header}).status_code == 200, (
                base
            )
            r = c.post(
                "/v1/config",
                json={"llm": {"model": "lan"}},
                headers={"Host": host_header, "Origin": base},
            )
            assert r.status_code == 200, base


def test_allowed_origins_from_config_and_env(tmp_path, monkeypatch):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        server=ServerConfig(allowed_origins=["http://localhost:5173"]),
    )
    app, _ = _app(tmp_path, cfg)
    with TestClient(app, base_url=BRAIN) as c:
        hdr = {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"}
        r = c.post("/v1/config", json={"llm": {"model": "dev-ui"}}, headers=hdr)
        assert r.status_code == 200
        assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert (
            c.post(
                "/v1/config", json={}, headers={"Origin": "http://localhost:5174"}
            ).status_code
            == 403
        )
    monkeypatch.setenv("SKYDIVE_ALLOWED_ORIGINS", "https://My-Dashboard.example:443/")
    monkeypatch.setenv("SKYDIVE_ALLOWED_HOSTS", "testserver,brain.lan")
    app, _ = _app(tmp_path)
    with TestClient(app, base_url="http://brain.lan:8790") as c:
        r = c.post(
            "/v1/config", json={}, headers={"Origin": "https://my-dashboard.example"}
        )
        assert r.status_code == 200
        assert (
            r.headers["access-control-allow-origin"] == "https://my-dashboard.example"
        )
        assert (
            c.post("/v1/config", json={}, headers={"Origin": EVIL}).status_code == 403
        )


def test_allowlisted_origin_gets_cors_headers_and_preflight(tmp_path):
    origin = "http://localhost:5173"
    cfg = AppConfig(
        vad=VADConfig(backend="energy"), server=ServerConfig(allowed_origins=[origin])
    )
    app, _ = _app(tmp_path, cfg)
    browser = {
        "Origin": origin,
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "cors",
    }
    with TestClient(app, base_url=BRAIN) as c:
        preflight = c.options(
            "/v1/config",
            headers={
                **browser,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, x-skydive-session-id",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin
        assert "POST" in preflight.headers["access-control-allow-methods"]
        allowed = preflight.headers["access-control-allow-headers"].lower()
        assert "content-type" in allowed and "x-skydive-session-id" in allowed

        updated = c.post(
            "/v1/config",
            json={"llm": {"model": "browser-ui"}},
            headers={**browser, "X-SkyDive-Session-Id": "browser"},
        )
        assert updated.status_code == 200
        assert updated.headers["access-control-allow-origin"] == origin
        assert "Origin" in updated.headers["vary"]


def test_cors_preflight_requires_explicit_origin_and_trusted_host(tmp_path):
    origin = "http://localhost:5173"
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        server=ServerConfig(allowed_origins=[origin, "*"], allowed_hosts=["*"]),
    )
    app, _ = _app(tmp_path, cfg)
    with TestClient(app, base_url=BRAIN) as c:
        for headers in (
            {"Origin": EVIL},
            {"Origin": "null"},
            {"Origin": origin, "Host": "untrusted.example"},
        ):
            preflight = c.options(
                "/v1/config",
                headers={
                    **headers,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert preflight.status_code == 403
            assert "access-control-allow-origin" not in preflight.headers
