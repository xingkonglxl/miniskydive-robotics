"""Regression tests for native desktop clients' offline input and reconnect behavior."""

import asyncio
import json
import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import websockets
import pytest

from linux import miniskydive_linux
from linux.miniskydive_linux import MiniSkydiveLinuxClient
from windows import miniskydive_win
from windows.miniskydive_win import MiniSkydiveWindowsClient

CLIENTS = (MiniSkydiveWindowsClient, MiniSkydiveLinuxClient)


@pytest.mark.parametrize("client_cls", CLIENTS)
def test_offline_enter_keeps_input_without_queuing_it(client_cls):
    client = client_cls.__new__(client_cls)
    client.out_queue = None
    client.net_loop = Mock()
    client.entry = Mock()
    client.entry.get.return_value = "synthetic user input"
    client._show_caption = Mock()
    client._on_submit_text()
    client.entry.delete.assert_not_called()
    client.net_loop.call_soon_threadsafe.assert_not_called()
    assert "Not sent" in client._show_caption.call_args.args[0]


@pytest.mark.parametrize("client_cls", CLIENTS)
def test_cross_thread_send_is_bound_to_its_original_connection_queue(client_cls):
    client = client_cls.__new__(client_cls)
    callbacks = []
    client.net_loop = SimpleNamespace(
        is_closed=lambda: False,
        call_soon_threadsafe=lambda *args: callbacks.append(args),
    )
    old = asyncio.Queue()
    client.out_queue = old
    assert client._post_net("json", {"synthetic": "message"})

    # Connection closes before the Tk-thread callback reaches the asyncio loop.
    new = asyncio.Queue()
    client.out_queue = new
    ((callback, data),) = callbacks
    callback(data)
    assert new.empty()
    assert old.get_nowait() == ("json", {"synthetic": "message"})


@pytest.mark.parametrize("mod, client_cls", [(miniskydive_win, MiniSkydiveWindowsClient), (miniskydive_linux, MiniSkydiveLinuxClient)])
def test_clean_disconnect_backs_off_and_reconnects_with_a_fresh_queue(monkeypatch, mod, client_cls):
    client = client_cls.__new__(client_cls)
    client.ws_url = "ws://valid.example/v1/session"
    client.ui_queue, client.stop_flag = queue.Queue(), threading.Event()
    client.out_queue, client.net_loop = None, None
    client.drive_consent = True
    client.live_on = False
    client.screen_w = client.screen_h = 1
    client.origin_x = client.origin_y = 0
    client._hydrate_saved_settings_to_backend = lambda: None
    retries = []
    queues = []
    requests = []
    results = []

    class CleanlyClosingSocket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def send(self, raw):
            msg = json.loads(raw)
            if msg["type"] == "session.create":
                requests.append(msg["data"]["mode"])
            elif msg["type"] == "computer.command.results":
                results.extend(msg["data"]["results"])

        async def __aiter__(self):
            queues.append(client.out_queue)
            if len(queues) == 1:
                yield json.dumps({"type": "session.created", "data": {
                    "session": "first", "mode": "drive", "drive_locked": False,
                }})
                return
            # A new socket may not borrow the previous grant, even before its own reply.
            command = json.dumps({"type": "computer.commands", "data": {
                "cmds": [{"cmd_id": "c1", "line": "click 1 2", "mode": "drive"}],
            }})
            yield command
            yield json.dumps({"type": "session.created", "data": {
                "session": "second", "mode": "dry-run", "drive_locked": True,
            }})
            yield command
            client.stop_flag.set()

    async def sleep(duration):
        retries.append((duration, client.out_queue, client.session_id, client.drive_enabled))

    monkeypatch.setattr(mod, "_ensure_loopback_no_proxy", lambda: None)
    monkeypatch.setattr(
        websockets, "connect", lambda *_a, **_kw: CleanlyClosingSocket()
    )
    monkeypatch.setattr(asyncio, "sleep", sleep)
    asyncio.run(asyncio.wait_for(client._network_main(), timeout=2))
    first, second = queues
    assert first is not None and second is not None and first is not second
    assert client.out_queue is None
    assert client.session_id == "" and not client.drive_enabled
    assert requests == ["drive", "drive"]
    assert [result["error"] for result in results] == ["drive_not_negotiated"] * 2
    assert retries == [(1.5, None, "", False)]
    assert list(client.ui_queue.queue) == [
        ("status", "Paused"),
        ("mode", "DRIVE"),
        ("mode", "DRY-RUN"),
        ("status", "Reconnecting"),
        ("status", "Paused"),
        ("say", "Dry-run only: backend locked Drive."),
    ]
