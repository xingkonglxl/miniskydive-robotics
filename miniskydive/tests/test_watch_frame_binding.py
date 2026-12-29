# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
from __future__ import annotations

import asyncio
import json
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from skydive_agent.agent.goal_runner import GoalRunner
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import MEDIA_HEADER, SkydiveAppSession
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.types import ActionCommand, ActionResult, ScreenFrame


def _jpeg(color: str = "black") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _session(tmp_path):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        agent=AgentConfig(dry_run=True, device_target="windows"),
    )
    cfg.context.runs_dir = str(tmp_path)
    return SkydiveAppSession(None, SkyDiveRuntime(cfg, llm=object(), asr=MockASR()))


def test_watch_metadata_resolves_its_frame_not_the_latest_frame(tmp_path):
    def packet(seq: int, color: str):
        jpeg = _jpeg(color)
        return MEDIA_HEADER.pack(1, 0.1, seq) + jpeg, jpeg

    async def check():
        session = _session(tmp_path)
        session._maybe_trigger_screen_watch = AsyncMock()
        packet_1, jpeg_1 = packet(1, "black")
        packet_2, _ = packet(2, "red")
        await session.handle_binary(packet_1)
        await session.handle_binary(packet_2)
        assert session.latest_app_frame is not None

        data = {"seq": 1, "change_ratio": 0.25}
        await session.handle_json(
            json.dumps({"type": "media.frame.meta", "data": data})
        )
        args, kwargs = session._maybe_trigger_screen_watch.call_args
        assert args == (data,)
        assert kwargs["frame_override"].jpeg_bytes == jpeg_1
        await session.handle_json(
            json.dumps({"type": "media.frame.meta", "data": {"seq": 999}})
        )
        assert session._maybe_trigger_screen_watch.await_count == 1

    asyncio.run(check())


@pytest.mark.parametrize("reply", ["meta", "result", "expired"])
def test_late_replies_do_not_redirect_clicks(tmp_path, reply):
    async def check():
        session = _session(tmp_path)
        session._maybe_trigger_screen_watch = AsyncMock()
        session.display_id = 11
        for seq in (1, 2):
            await session.handle_binary(MEDIA_HEADER.pack(1, 0.1, seq) + _jpeg())

        async def deliver(seq, display):
            data = {"seq": seq, "display": display}
            message = "media.frame.meta" if reply == "meta" else "media.frame.result"
            if reply != "meta":
                data.update(request_id=str(seq), ok=True)
            if reply == "result":
                future = asyncio.get_running_loop().create_future()
                session._fresh_frame_futures[str(seq)] = future
            await session.handle_json(json.dumps({"type": message, "data": data}))
            if reply == "result":
                return future.result()
            if reply == "meta":
                return session._maybe_trigger_screen_watch.await_args.kwargs["frame_override"]

        await deliver(2, 22)
        current = session.latest_app_frame
        assert current.display_id == session.display_id == 22
        older = await deliver(1, 11)
        assert session.latest_app_frame is current
        assert session.display_id == 22

        session.emit = AsyncMock()
        session.request_cmd = AsyncMock(return_value={"ok": True})
        command = ActionCommand("click", {"x": 4, "y": 4}, "click 4 4")
        if reply != "expired":
            assert (older.seq, older.display_id) == (1, 11)
            for cmd in (command, ActionCommand("type", {"text": "abc"}, "type abc"),
                        ActionCommand("pen", {"points": [[1, 1], [4, 4]]}, "pen 1 1 4 4")):
                result = await session.runtime.executor.execute(cmd, older)
                assert not result.ok and result.error == "stale_display_target"
            session.emit.assert_not_awaited()
            session.request_cmd.assert_not_awaited()
            for verb in ("say", "done", "mouse_up"):
                cmd = ActionCommand(verb, {"text": "ok", "x": 4, "y": 4}, verb)
                assert (await session.runtime.executor.execute(cmd, older)).ok

        await session.runtime.executor.execute(command, current)
        item = session.request_cmd.await_args.args[1]
        assert (item["frame_seq"], item["target"]["display"]) == (2, 22)

    asyncio.run(check())


def test_background_archive_uses_keyword_and_survives_disk_error(
    tmp_path, monkeypatch, capsys
):
    async def check():
        cfg = AppConfig(
            vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True)
        )
        cfg.context.runs_dir = str(tmp_path)
        cfg.agent.proactive_screen_watch = True
        runtime = SkyDiveRuntime(cfg, llm=object(), asr=MockASR())
        session = SkydiveAppSession(None, runtime)
        session.live_on = True
        session._consecutive_watch_noops = 6
        session._last_bg_archive_at = float("-inf")
        frame = ScreenFrame(jpeg_bytes=_jpeg(), width=8, height=8, seq=10, ts=0.1, display_id=22)

        await session._maybe_trigger_screen_watch(
            {"change_ratio": 0.4}, frame_override=frame
        )
        assert session.runtime._latest_frame is not None
        assert session.runtime._latest_frame.display_id == 22
        events = (session.runtime.history.session_dir / "events.jsonl").read_text(
            encoding="utf-8"
        )
        assert "background_observe" in events

        session.runtime._latest_frame = None
        session._last_bg_archive_at = float("-inf")

        def save_failed(_frame, *, label):
            assert label == "background_observe"
            raise OSError("synthetic disk failure")

        monkeypatch.setattr(session.runtime.history, "save_frame", save_failed)
        await session._maybe_trigger_screen_watch(
            {"change_ratio": 0.4}, frame_override=frame
        )
        assert session.runtime._latest_frame is None
        assert "Could not archive background frame" in capsys.readouterr().out

    asyncio.run(check())


@pytest.mark.parametrize("display", [0, -1, True, "22", 0x100000000])
def test_invalid_frame_display_does_not_replace_target(tmp_path, display):
    async def check():
        session = _session(tmp_path)
        session.display_id = 22
        await session.handle_binary(MEDIA_HEADER.pack(1, 0.1, 1) + _jpeg())
        await session.handle_json(
            json.dumps({"type": "media.frame.meta", "data": {"seq": 1, "display": display}})
        )
        assert session.display_id == 22
        assert session.latest_app_frame is not None
        assert session.latest_app_frame.display_id is None

    asyncio.run(check())


def test_display_id_survives_history_and_runtime_frame_rebuilds(tmp_path):
    buf = BytesIO()
    Image.new("RGB", (1600, 900), (24, 64, 120)).save(buf, format="JPEG", quality=80)
    original = ScreenFrame(
        jpeg_bytes=buf.getvalue(), width=1600, height=900, seq=7, display_id=22
    )
    history = HistoryStore(tmp_path, session_id="display-metadata")
    saved = history.save_frame(original, label="initial")
    assert saved.display_id == 22 and saved.saved_path

    rt = SkyDiveRuntime(
        AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True)),
        llm=object(),
        asr=MockASR(),
        history=history,
    )
    compact = rt._downscale_frame(saved, 800)
    assert compact.width == 800 and compact.display_id == 22
    stored = rt._store_captured_frame(saved, "stored")
    assert stored.display_id == 22
    rt._latest_frame = None
    ingested = rt._ingest_live_frame(original, label="live")
    assert ingested.display_id == 22

    move = ActionCommand("move", {"x": 20, "y": 30}, "move 20 30")
    annotated, point = rt._annotate_pointer_marker(
        compact, [ActionResult(command=move, ok=True)], coord_space="pixel"
    )
    assert annotated is not None and annotated.display_id == 22 and point == (20, 30)
    first, extras = rt._sample_motion_frames([saved, stored], max_frames=2)
    assert first is not None and first.display_id == 22 and extras[0].display_id == 22


def test_identical_frames_on_different_displays_are_not_collapsed(tmp_path):
    rt = SkyDiveRuntime(
        AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True)),
        llm=object(), asr=MockASR(), history=HistoryStore(tmp_path, session_id="cross-display"),
    )
    first = ScreenFrame(_jpeg(), 8, 8, display_id=11)
    second = ScreenFrame(first.jpeg_bytes, 8, 8, display_id=22)
    for frame in (first, first, second):
        rt.push_live_stream_update(frame=frame)
    assert rt._live_stream_frames == [first, second]
    assert [fr.display_id for fr in rt._drain_live_frames(label="live")] == [11, 22]

    captured = []
    runner = GoalRunner(rt, "inspect both screens", source="text")
    asyncio.run(runner._archive_changed_thinking_frames(
        [second, first], last_frame=second, captured_frames=captured
    ))
    assert [fr.display_id for fr in captured] == [11]


def test_display_switch_during_dispatch_cancels_input(tmp_path):
    async def check():
        session = _session(tmp_path)
        frame = ScreenFrame(_jpeg(), 8, 8, display_id=11)
        session.latest_app_frame = frame
        session.display_id = 11

        async def switch(event, **kwargs):
            if event == "computer.safety.started":
                session.display_id = 22

        session.emit = AsyncMock(side_effect=switch)
        session.request_cmd = AsyncMock(return_value={"ok": True})
        cmd = ActionCommand("click", {"x": 4, "y": 4}, "click 4 4")
        result = await session.runtime.executor.execute(cmd, frame)
        assert not result.ok and result.error == "stale_display_target"
        session.request_cmd.assert_not_awaited()
        assert not any(call.args[0] == "cursor.move" for call in session.emit.await_args_list)

    asyncio.run(check())
