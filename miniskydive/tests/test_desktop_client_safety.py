# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Safety regressions for native Linux and Windows companion clients."""

from __future__ import annotations

import asyncio
import io
import json
import os
import queue
import threading
from types import SimpleNamespace

import pytest
import websockets

from skydive_agent.actions import client_safety
from linux import miniskydive_linux
from windows import miniskydive_win


CLIENT_CASES = (
    (miniskydive_linux, miniskydive_linux.MiniSkydiveLinuxClient, "linux"),
    (miniskydive_win, miniskydive_win.MiniSkydiveWindowsClient, "win"),
)
CLIENTS = tuple(client_cls for _, client_cls, _ in CLIENT_CASES)


@pytest.mark.parametrize("client_cls", CLIENTS)
def test_invalid_wire_commands_do_not_interrupt_the_batch(client_cls):
    client = client_cls.__new__(client_cls)
    client.drive_consent = True
    client.ui_queue = queue.Queue()
    client._set_session({"session": "active", "mode": "drive", "drive_locked": False})
    calls = []

    class Executor:
        async def execute(self, command, frame):
            calls.append(command.raw)
            return SimpleNamespace(ok=True, error=None)

    client.executor = Executor()
    batch = [
        None,
        {"line": "click bad 360"},
        {"line": "click 1e999 2"},
        {"line": "press +"},
        {"line": '{"verb":"click","x":1,"y":2}'},
        {"line": "click 1 2", "target": "malformed"},
        {"line": 'open_app "Terminal"'},
        {"line": 'done ""'},
        {"line": 'type "double check"'},
    ]

    async def run():
        return [
            await client._handle_computer_command(
                {"mode": "drive", "cmd_id": str(index), **item} if item is not None else None, None
            )
            for index, item in enumerate(batch)
        ]

    results = asyncio.run(run())
    assert all(not r["ok"] and r["error"] == "invalid_computer_command" for r in results[:-2])
    assert all(r["ok"] for r in results[-2:])
    assert results[-1]["cmd_id"] == str(len(batch) - 1)
    assert calls == ['type "double check"']


@pytest.mark.parametrize("client_cls", CLIENTS)
@pytest.mark.parametrize(
    ("mode", "consent", "executes"),
    [
        (None, True, False),
        ("dry-run", True, False),
        ("background", True, False),
        ("drive", False, False),
        ("drive", True, True),
    ],
)
def test_client_requires_explicit_drive_mode_and_local_consent(
    client_cls, mode, consent, executes
):
    client = client_cls.__new__(client_cls)
    client.drive_consent = consent
    client.screen_w, client.screen_h = 1280, 800
    client.ui_queue = queue.Queue()
    client._set_session({"session": "active", "mode": "drive", "drive_locked": False})
    calls = []

    class Executor:
        async def execute(self, command, frame):
            calls.append((command.raw, frame))
            return SimpleNamespace(ok=True, error=None)

    client.executor = Executor()
    item = {"cmd_id": "c1", "line": "click 100 200 left", "target": {"x": 100, "y": 200}}
    if mode is not None:
        item["mode"] = mode
    result = asyncio.run(
        client._handle_computer_command(item, SimpleNamespace(width=1280, height=800))
    )
    assert result["cmd_id"] == "c1"
    if mode == "drive" and not consent:
        assert result["ok"] is False and result["error"] == "local_drive_consent_required"
    else:
        assert result["ok"] is True and result["error"] is None
    assert bool(calls) is executes


@pytest.mark.parametrize("client_cls", CLIENTS)
@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"mode": "drive", "drive_locked": False},
        {"session": "s", "mode": "drive"},
        {"session": "s", "mode": "drive", "drive_locked": 0},
        {"session": "s", "mode": "drive", "drive_locked": True},
        {"session": "s", "mode": "dry-run", "drive_locked": False},
        {"session": "s", "mode": "DRIVE", "drive_locked": False},
    ],
)
def test_requested_drive_needs_an_explicit_unlocked_session(client_cls, reply):
    client = client_cls.__new__(client_cls)
    client.drive_consent = True
    client.ui_queue = queue.Queue()
    client._set_session(reply)
    assert client.drive_consent and not client.drive_enabled
    kind, text = client.ui_queue.get_nowait()
    assert kind == "say" and "Dry-run" in text
    result = asyncio.run(client._handle_computer_command({"line": "click 1 2", "mode": "drive"}, None))
    assert result["ok"] is False and result["error"] == "drive_not_negotiated"


@pytest.mark.parametrize(
    ("mode", "expected_ok", "expected_error"),
    [
        ("drive", False, "invalid_computer_command"),
        ("dry-run", True, None),
    ],
)
@pytest.mark.parametrize("client_cls", CLIENTS)
def test_unparseable_command_is_only_acknowledged_in_rehearsal(
    client_cls, mode, expected_ok, expected_error
):
    client = client_cls.__new__(client_cls)
    client.drive_consent = True
    client.screen_w, client.screen_h = 1280, 800
    client.ui_queue = queue.Queue()

    class FailIfCalled:
        async def execute(self, _command, _frame):
            raise AssertionError("unparseable command must not reach the executor")

    client.executor = FailIfCalled()
    result = asyncio.run(
        client._handle_computer_command(
            {"cmd_id": "bad", "line": "not_a_command ???", "mode": mode},
            SimpleNamespace(width=1280, height=800),
        )
    )
    assert result["ok"] is expected_ok
    assert result["error"] == expected_error


@pytest.mark.parametrize("mod, client_cls, prefix", CLIENT_CASES)
def test_asr_secret_is_bound_to_endpoint_on_save_and_reload(tmp_path, monkeypatch, mod, client_cls, prefix):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(mod, f"_{prefix}_settings_path", lambda: path)
    endpoint_a = "https://asr-a.example/v1/audio/transcriptions"
    endpoint_b = "https://asr-b.example/v1/audio/transcriptions"
    posts = []
    gets = []
    server = {
        "url": "https://vision.example/v1",
        "model": "vision",
        "llm": {"dialect": "deepseek", "base_url": "https://vision.example/v1", "model": "vision"},
        "asr": {"mode": "http", "endpoint": endpoint_a},
    }

    def fake_open(req, timeout):
        if isinstance(req, str):
            gets.append(req)
            return io.BytesIO(json.dumps(server).encode())
        payload = json.loads(req.data)
        posts.append(payload)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(mod._NO_PROXY_OPENER, "open", fake_open)
    save = mod._save_linux_settings if prefix == "linux" else mod._save_win_settings
    save({"asr_mode": "http", "asr_endpoint": endpoint_a + "/", "asr_api_key": "secret-a"})
    saved = json.loads(path.read_text())
    assert saved["asr_endpoint"] == endpoint_a and saved["asr_api_key"] == "secret-a"

    client = client_cls.__new__(client_cls)
    client.ws_url = "ws://127.0.0.1:8790/v1/session"
    client.fresh_backend = False
    client.launch_target = None
    client._hydrate_saved_settings_to_backend()
    assert len(gets) == 1
    assert posts[-1]["asr_endpoint"] == endpoint_a
    assert posts[-1]["asr"]["api_key"] == "secret-a"

    # A different backend endpoint must not receive the previously saved key.
    server["asr"]["endpoint"] = endpoint_b
    posts.clear()
    client._hydrate_saved_settings_to_backend()
    assert all("secret-a" not in json.dumps(post) for post in posts)
    assert all("asr" not in post and "asr_endpoint" not in post for post in posts)
    saved = json.loads(path.read_text())
    assert saved["asr_api_key"] == "secret-a" and saved["asr_endpoint"] == endpoint_a

    # A newly spawned backend restores its saved endpoint/key even when the client
    # does not own backend shutdown (for example phone mode).
    client.fresh_backend = True
    posts.clear()
    gets.clear()
    client._hydrate_saved_settings_to_backend()
    assert gets == []
    assert posts[-1]["asr_endpoint"] == endpoint_a
    assert posts[-1]["asr"]["api_key"] == "secret-a"
    assert client.fresh_backend is False
    saved = json.loads(path.read_text())
    assert saved["asr_api_key"] == "secret-a" and saved["asr_endpoint"] == endpoint_a

    # Reconnecting after the one-time fresh restore must respect any endpoint
    # change made to the backend in the meantime.
    server["asr"]["endpoint"] = endpoint_b
    posts.clear()
    client._hydrate_saved_settings_to_backend()
    assert all("secret-a" not in json.dumps(post) for post in posts)

    # Changing or clearing the endpoint also removes its bound key immediately.
    save({"asr_mode": "http", "asr_endpoint": endpoint_a, "asr_api_key": "secret-a"})
    save({"asr_endpoint": endpoint_a + "/"})
    assert json.loads(path.read_text())["asr_api_key"] == "secret-a"
    save({"asr_endpoint": ""})
    saved = json.loads(path.read_text())
    assert saved["asr_endpoint"] == "" and "asr_api_key" not in saved

    # Legacy unbound settings are never sent and are removed during hydration.
    path.write_text(json.dumps({"asr_mode": "http", "asr_api_key": "legacy"}))
    server["asr"]["endpoint"] = endpoint_a
    posts.clear()
    client._hydrate_saved_settings_to_backend()
    assert all("legacy" not in json.dumps(post) for post in posts)
    assert "asr_api_key" not in json.loads(path.read_text())

    # Empty saved and backend endpoints must never be considered a key match.
    path.write_text(json.dumps({"asr_mode": "http", "asr_api_key": "empty-bound"}))
    server["asr"]["endpoint"] = ""
    posts.clear()
    client._hydrate_saved_settings_to_backend()
    assert all("empty-bound" not in json.dumps(post) for post in posts)
    assert "asr_api_key" not in json.loads(path.read_text())


@pytest.mark.parametrize("mod, client_cls, prefix", CLIENT_CASES)
def test_explicit_launch_target_precedes_saved_target(tmp_path, monkeypatch, mod, client_cls, prefix):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(mod, f"_{prefix}_settings_path", lambda: path)
    saved_target = "linux" if prefix == "linux" else "windows"
    save = mod._save_linux_settings if prefix == "linux" else mod._save_win_settings
    posts = []

    def fake_open(req, timeout):
        if isinstance(req, str):
            return io.BytesIO(b"{}")
        posts.append(json.loads(req.data))
        return io.BytesIO(b"{}")

    monkeypatch.setattr(mod._NO_PROXY_OPENER, "open", fake_open)
    client = client_cls.__new__(client_cls)
    client.ws_url = "ws://127.0.0.1:8790/v1/session"
    client.fresh_backend = False
    client.launch_target = "android"
    client._hydrate_saved_settings_to_backend()
    assert posts == [{"device_target": "android"}]
    assert not path.exists()

    save({"device_target": saved_target})
    posts.clear()
    client._hydrate_saved_settings_to_backend()
    assert posts == [{"device_target": "android"}]
    assert json.loads(path.read_text())["device_target"] == saved_target

    posts.clear()
    client.launch_target = None
    client._hydrate_saved_settings_to_backend()
    assert posts[-1] == {"device_target": saved_target}


@pytest.mark.parametrize("mod, client_cls, prefix", CLIENT_CASES)
def test_explicit_target_failure_retries_before_connecting(
    tmp_path, monkeypatch, mod, client_cls, prefix
):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(mod, f"_{prefix}_settings_path", lambda: path)

    def fail_target(_req, **_kwargs):
        raise OSError("backend refused target update")

    monkeypatch.setattr(mod._NO_PROXY_OPENER, "open", fail_target)
    client = client_cls.__new__(client_cls)
    client.ws_url = "ws://127.0.0.1:8790/v1/session"
    client.fresh_backend = True
    client.launch_target = "android"
    with pytest.raises(OSError, match="refused target update"):
        client._hydrate_saved_settings_to_backend()
    assert client.fresh_backend is True

    client.ui_queue, client.stop_flag = queue.Queue(), threading.Event()
    connect_calls = []

    def connect(*_a, **_kw):
        connect_calls.append(True)
        raise AssertionError("websocket must not connect before target update succeeds")

    async def stop_after_retry(_delay):
        client.stop_flag.set()

    monkeypatch.setattr(mod, "_ensure_loopback_no_proxy", lambda: None)
    monkeypatch.setattr(websockets, "connect", connect)
    monkeypatch.setattr(asyncio, "sleep", stop_after_retry)
    asyncio.run(client._network_main())
    assert connect_calls == []
    assert list(client.ui_queue.queue) == [("status", "Reconnecting")]


def test_backend_port_probe_distinguishes_free_healthy_and_occupied(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise ConnectionRefusedError()

    monkeypatch.setattr(client_safety.socket, "create_connection", unavailable)
    assert client_safety.probe_backend_port(8790) == 10

    monkeypatch.setattr(client_safety.socket, "create_connection", lambda *_a, **_kw: io.BytesIO())
    monkeypatch.setattr(client_safety.NO_PROXY_OPENER, "open", unavailable)
    assert client_safety.probe_backend_port(8790) == 20

    health = {"session_id": "s-test", "uptime_s": 1.5, "state": "idle", "active_sessions": 1}
    monkeypatch.setattr(
        client_safety.NO_PROXY_OPENER, "open", lambda *_a, **_kw: io.BytesIO(json.dumps(health).encode())
    )
    assert client_safety.probe_backend_port(8790) == 0
    health["active_sessions"] = True
    assert client_safety.probe_backend_port(8790) == 20

    unrelated = io.BytesIO(b"<html>not MiniSkydive</html>")
    monkeypatch.setattr(client_safety.NO_PROXY_OPENER, "open", lambda *_a, **_kw: unrelated)
    assert client_safety.probe_backend_port(8790) == 20


def test_settings_payload_validates_model_and_llm_endpoint():
    common = {
        "dialect": "deepseek",
        "url": "https://api.example/v1",
        "model": "vision-model",
        "virtual_cursor": True,
        "asr_mode": "local",
        "api_key": "",
        "asr_key": "",
        "asr_endpoint": "",
        "initial_llm_scope": ("http", "https://api.example/v1"),
    }
    payload, error = client_safety.build_settings_payload(**common)
    assert error is None and payload["url"] == "https://api.example/v1"

    for change in (
        {"model": "   "},
        {"url": "ftp://api.example/v1"},
        {"url": "https://"},
        {"url": "http://remote.example/v1"},
    ):
        payload, error = client_safety.build_settings_payload(**{**common, **change})
        assert payload is None and error


def test_realtime_settings_validation_ignores_environment_credentials(monkeypatch):
    get_env = os.environ.get

    def reject_credential_lookup(name, default=None):
        if name == "SKYDIVE_API_TOKEN":
            pytest.fail("Desktop URL validation must not read credentials")
        return get_env(name, default)

    monkeypatch.setattr(os.environ, "get", reject_credential_lookup)
    url = "wss://api.example/v1/realtime"
    payload, error = client_safety.build_settings_payload(
        dialect="openai_realtime", url=url, model="voice-model", virtual_cursor=True,
        asr_mode="local", api_key="", asr_key="", asr_endpoint="",
        initial_llm_scope=("openai_realtime", url),
    )
    assert error is None and "token" not in payload


def test_desktop_argument_parser_controls_live_consent():
    parser = client_safety.desktop_argument_parser("Test")
    assert parser.parse_args([]).live is False
    assert parser.parse_args(["--dry-run"]).live is False
    assert parser.parse_args(["--live"]).live is True
    with pytest.raises(SystemExit):
        parser.parse_args(["--dry-run", "--live"])
