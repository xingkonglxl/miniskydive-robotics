from __future__ import annotations

import asyncio
import json
from io import BytesIO
from unittest.mock import AsyncMock

from PIL import Image

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import MEDIA_HEADER, SkydiveAppSession
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, VADConfig
from skydive_agent.types import ScreenFrame


def _jpeg(color: str = "black") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def test_watch_metadata_resolves_its_frame_not_the_latest_frame(tmp_path):
    def packet(seq: int, color: str):
        jpeg = _jpeg(color)
        return MEDIA_HEADER.pack(1, 0.1, seq) + jpeg, jpeg

    async def check():
        cfg = AppConfig(
            vad=VADConfig(backend="energy"),
            agent=AgentConfig(dry_run=True, device_target="windows"),
        )
        cfg.context.runs_dir = str(tmp_path)
        session = SkydiveAppSession(
            None, SkyDiveRuntime(cfg, llm=object(), asr=MockASR())
        )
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
        frame = ScreenFrame(jpeg_bytes=_jpeg(), width=8, height=8, seq=10, ts=0.1)

        await session._maybe_trigger_screen_watch(
            {"change_ratio": 0.4}, frame_override=frame
        )
        assert session.runtime._latest_frame is not None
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
