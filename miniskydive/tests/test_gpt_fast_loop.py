"""Focused tests for the opt-in local GPT fast loop."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image, ImageDraw

from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm import responses_bridge
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.types import ActionCommand, ActionResult, ScreenFrame


def _scene(pos: int) -> bytes:
    im = Image.new("RGB", (320, 180), (170, 180, 190))
    d = ImageDraw.Draw(im)
    d.rectangle((10, 20, 80, 60), fill=(60, 80, 30))
    d.ellipse((pos, 70, pos + 24, 94), fill=(20, 20, 20))
    d.ellipse((230, 130, 250, 150), fill=(240, 240, 240))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


class _ScriptLLM:
    def __init__(self, actions: list[str], *, tail_delay: float = 0.0) -> None:
        self.actions = actions
        self.tail_delay = tail_delay
        self.fast_messages: list[list[dict[str, Any]]] = []
        self.reflect_calls = 0
        self.last_usage: dict[str, Any] = {}
        self.last_ttft_ms: float | None = 1.0
        self.stream_end_times: list[float] = []

    async def stream_fast_action(
        self, messages: list[dict[str, Any]]
    ) -> AsyncIterator[str]:
        self.fast_messages.append(messages)
        index = len(self.fast_messages) - 1
        yield self.actions[min(index, len(self.actions) - 1)] + "\n"
        if index == 0 and self.tail_delay:
            await asyncio.sleep(self.tail_delay)
        if index == 0:
            self.stream_end_times.append(time.monotonic())

    async def reflect_low_thinking(
        self, messages: list[dict[str, Any]]
    ) -> LLMCallResult:
        self.reflect_calls += 1
        return LLMCallResult(
            content=json.dumps(
                {
                    "task_completed": True,
                    "should_continue": False,
                    "next_action_plan": "",
                }
            ),
            elapsed_ms=1.0,
        )

    async def aclose(self) -> None:
        return None


def _config(*, settle_ms: int = 0, timeout_ms: int = 80) -> AppConfig:
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.llm.base_url = responses_bridge.BASE
    cfg.llm.model = responses_bridge.GPT
    cfg.llm.bridge_effort = "low"
    cfg.agent.device_target = "macos"
    cfg.agent.dry_run = False
    cfg.agent.gpt_fast_loop = True
    cfg.agent.post_action_settle_ms = settle_ms
    cfg.agent.post_action_fresh_timeout_ms = timeout_ms
    cfg.agent.reflect_mode = "always"
    cfg.context.persistent_desktop_memory = False
    cfg.context.restore_recent_memory = False
    return cfg


def _make_runtime(
    tmp_path,
    llm: _ScriptLLM,
    fresh,
    *,
    cfg: AppConfig | None = None,
    execute=None,
    display=None,
) -> tuple[SkyDiveRuntime, list[Any]]:
    cfg = cfg or _config()
    events: list[Any] = []

    async def record(ev):
        events.append(ev.to_dict())

    async def default_execute(
        cmd: ActionCommand, frame: ScreenFrame | None
    ) -> ActionResult:
        return ActionResult(command=cmd, ok=True, elapsed_ms=1.0)

    rt = SkyDiveRuntime(
        cfg,
        llm=llm,
        asr=MockASR(),
        executor=CallbackExecutor(execute or default_execute),
        history=HistoryStore(tmp_path, session_id="gpt-fast-loop"),
        fresh_frame_provider=fresh,
        display_provider=display,
    )
    rt.on_event(record)
    rt.update_frame(_scene(100), 320, 180, label="initial")
    return rt, events


def test_gpt_settles_and_captures_while_model_tail_is_still_streaming(tmp_path):
    captured_at: list[float] = []

    async def fresh(seq: int) -> ScreenFrame:
        captured_at.append(time.monotonic())
        return ScreenFrame(_scene(150), 320, 180, seq=seq, ts=time.time())

    llm = _ScriptLLM(["click 300 100", 'done "done"'], tail_delay=0.34)
    cfg = _config(settle_ms=160)
    rt, _ = _make_runtime(tmp_path, llm, fresh, cfg=cfg)
    started = time.monotonic()
    result = asyncio.run(rt.submit_text("完成操作", wait=True))

    assert result["status"] == "completed"
    assert len(llm.fast_messages) == 2
    assert len(captured_at) == 1
    # The post-action capture ran while the first response was still streaming.
    assert llm.stream_end_times[0] - captured_at[0] >= 0.08
    assert captured_at[0] - started >= 0.14
    # The second prompt has the fresh post-action frame, marked at the click.
    content = llm.fast_messages[1][-1]["content"]
    images = [
        p["image_url"]["url"].split(",", 1)[1]
        for p in content
        if p.get("type") == "image_url"
    ]
    assert images
    with Image.open(io.BytesIO(base64.b64decode(images[-1]))) as sent:
        r, g, b = sent.convert("RGB").getpixel((300, 100))
    assert r > 180 and g < 100 and b < 100, (r, g, b)
    assert llm.reflect_calls == 1  # final completion is still independently verified


def test_gpt_defers_one_visually_progressive_repeat_then_forces_verification(tmp_path):
    frames = iter([_scene(140), _scene(165), _scene(190)])

    async def fresh(seq: int) -> ScreenFrame:
        return ScreenFrame(next(frames), 320, 180, seq=seq, ts=time.time())

    llm = _ScriptLLM(["click 250 150", "click 250 150", "click 250 150"])
    rt, events = _make_runtime(tmp_path, llm, fresh)
    result = asyncio.run(rt.submit_text("可重复点同一按钮调节数值", wait=True))

    assert result["status"] == "completed"
    assert len(llm.fast_messages) == 3
    assert llm.reflect_calls == 1  # only after the bounded third identical click
    progress = [e for e in events if e["type"] == "action.progress"]
    assert len(progress) == 1
    assert progress[0]["data"]["reason"] == "visible_increment"
    # The first repeated action was allowed after a fresh frame plus scene change;
    # a third identical action still receives a slow-planner review.
    assert any(e["type"] == "reflection.json" for e in events)


def test_gpt_repeat_with_stale_frame_stops_for_verification(tmp_path):
    old_ts = time.time() - 2.0
    old_jpg = _scene(100)

    async def stale(seq: int) -> ScreenFrame:
        return ScreenFrame(old_jpg, 320, 180, seq=seq, ts=old_ts)

    llm = _ScriptLLM(["click 250 150", "click 250 150", "click 250 150"])
    rt, events = _make_runtime(tmp_path, llm, stale)
    result = asyncio.run(rt.submit_text("可重复点同一按钮调节数值", wait=True))

    assert result["status"] == "completed"
    assert len(llm.fast_messages) == 2
    assert llm.reflect_calls == 1
    assert not any(e["type"] == "action.progress" for e in events)
    content = llm.fast_messages[1][-1]["content"]
    prompt_text = (
        content
        if isinstance(content, str)
        else "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    )
    assert "could NOT be confirmed as fresh" in prompt_text


def test_gpt_repeat_with_unchanged_scene_or_changed_display_does_not_defer(tmp_path):
    for mode in ("unchanged", "display"):
        folder = tmp_path / mode
        display = {"id": 1}
        first = _scene(130)
        sequence = (
            [first, first, first]
            if mode == "unchanged"
            else [_scene(140), _scene(165), _scene(190)]
        )
        frames = iter(sequence)

        async def fresh(seq: int) -> ScreenFrame:
            return ScreenFrame(next(frames), 320, 180, seq=seq, ts=time.time())

        async def move(cmd: ActionCommand, frame: ScreenFrame | None) -> ActionResult:
            if mode == "display" and cmd.verb == "click":
                # The first action keeps the target display; the second crosses it.
                if getattr(move, "count", 0) >= 1:
                    display["id"] = 2
                move.count = getattr(move, "count", 0) + 1
            return ActionResult(command=cmd, ok=True, elapsed_ms=1.0)

        llm = _ScriptLLM(["click 250 150", "click 250 150", "click 250 150"])
        rt, events = _make_runtime(
            folder, llm, fresh, execute=move, display=lambda: display["id"]
        )
        result = asyncio.run(rt.submit_text("可重复点同一按钮调节数值", wait=True))
        assert result["status"] == "completed"
        assert len(llm.fast_messages) == 2, mode
        assert not any(e["type"] == "action.progress" for e in events), mode


@pytest.mark.parametrize("stage", ["model_probe", "initial_frame"])
def test_preparation_failure_resets_runtime_state(tmp_path, stage):
    llm = _ScriptLLM([])
    rt, events = _make_runtime(tmp_path, llm, None)
    failure = RuntimeError(stage)
    if stage == "model_probe":
        llm.detect_max_model_len = AsyncMock(side_effect=failure)
    else:
        rt._frame_provider = Mock(side_effect=failure)

    result = asyncio.run(rt.submit_text("测试任务"))

    assert result["status"] == "error" and result["error"] == stage
    assert rt.is_idle and rt._current_goal is None
    started = stage == "initial_frame"
    assert rt._tasks_processed == rt._user_request_count == int(started)
    lifecycle = [ev["type"] for ev in events if ev["type"].startswith("task.")]
    assert lifecycle == (["task.started", "task.completed"] if started else [])


def test_voice_changed_initial_frame_reuses_candidate_once(tmp_path):
    rt, _ = _make_runtime(tmp_path, _ScriptLLM(['say "好的"\ndone']), None)
    previous = rt.latest_frame
    assert previous is not None
    rt._last_visual_seq_seen = previous.seq
    candidate = ScreenFrame(_scene(190), 320, 180, seq=previous.seq + 1)
    rt._frame_provider = Mock(return_value=candidate)

    result = asyncio.run(rt.submit_text("测试语音", source="voice"))

    assert result["status"] == "completed"
    rt._frame_provider.assert_called_once_with(previous.seq + 1)
    prepared = rt.latest_frame
    assert prepared is not None
    assert prepared.seq == candidate.seq and prepared.ts == candidate.ts
    assert prepared.jpeg_bytes == candidate.jpeg_bytes


def test_action_uses_the_frame_sent_before_the_screen_changed(tmp_path):
    class MovingScene(_ScriptLLM):
        async def stream_fast_action(self, messages):
            rt._latest_frame = ScreenFrame(_scene(150), 320, 180, display_id=22)
            async for chunk in super().stream_fast_action(messages):
                yield chunk

    execute = AsyncMock(side_effect=lambda cmd, frame: ActionResult(command=cmd))
    rt, _ = _make_runtime(tmp_path, MovingScene(["click 100 70"]), None, execute=execute)
    shown = ScreenFrame(_scene(100), 320, 180, display_id=11)
    rt._latest_frame = shown
    result = asyncio.run(rt.submit_text("点击目标", wait=True))
    assert result["status"] == "completed"
    assert [call.args[1].display_id for call in execute.await_args_list] == [11, 22]


def test_failed_fast_stream_cancels_capture_before_interrupt_log(tmp_path):
    capture_started = asyncio.Event()
    order = []

    async def blocked_fresh(_seq: int):
        capture_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            order.append("capture closed")

    class BrokenStreamLLM(_ScriptLLM):
        async def stream_fast_action(self, messages):
            yield "click 300 100\n"
            await asyncio.wait_for(capture_started.wait(), timeout=1.0)
            raise RuntimeError("stream broke")

    rt, _ = _make_runtime(tmp_path, BrokenStreamLLM([]), blocked_fresh)

    def log_actions(step, raw_lines, results, **kwargs):
        order.append(raw_lines)

    rt.history.log_actions = log_actions
    result = asyncio.run(rt.submit_text("点击按钮"))

    assert result["status"] == "error" and result["error"] == "stream broke"
    assert order == ["capture closed", "click 300 100\n# interrupted by user"]
