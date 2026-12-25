"""Regression tests for the Windows session's offline input and reconnect behavior."""

import asyncio
import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import websockets

from windows import miniskydive_win
from windows.miniskydive_win import MiniSkydiveWindowsClient


def test_offline_enter_keeps_input_without_queuing_it():
    client = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
    client.out_queue = None
    client.net_loop = Mock()
    client.entry = Mock()
    client.entry.get.return_value = "synthetic user input"
    client._show_caption = Mock()
    client._on_submit_text()
    client.entry.delete.assert_not_called()
    client.net_loop.call_soon_threadsafe.assert_not_called()
    assert "Not sent" in client._show_caption.call_args.args[0]


def test_cross_thread_send_is_bound_to_its_original_connection_queue():
    client = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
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


def test_clean_disconnect_backs_off_and_reconnects_with_a_fresh_queue(monkeypatch):
    client = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
    client.ws_url = "ws://valid.example/v1/session"
    client.ui_queue, client.stop_flag = queue.Queue(), threading.Event()
    client.out_queue, client.net_loop = None, None
    client.live_on = False
    client.screen_w = client.screen_h = 1
    client._hydrate_saved_settings_to_backend = lambda: None
    retries = []
    queues = []

    class CleanlyClosingSocket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def send(self, _data):
            pass

        def __aiter__(self):
            return self

        async def __anext__(self):
            queues.append(client.out_queue)
            if len(queues) == 2:
                client.stop_flag.set()
            raise StopAsyncIteration

    async def sleep(duration):
        retries.append((duration, client.out_queue))

    monkeypatch.setattr(miniskydive_win, "_ensure_loopback_no_proxy", lambda: None)
    monkeypatch.setattr(
        websockets, "connect", lambda *_a, **_kw: CleanlyClosingSocket()
    )
    monkeypatch.setattr(asyncio, "sleep", sleep)
    asyncio.run(asyncio.wait_for(client._network_main(), timeout=2))
    first, second = queues
    assert first is not None and second is not None and first is not second
    assert client.out_queue is None
    assert retries == [(1.5, None)]
    assert list(client.ui_queue.queue) == [
        ("status", "Paused"),
        ("status", "Reconnecting"),
        ("status", "Paused"),
    ]
