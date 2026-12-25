from __future__ import annotations

import asyncio
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from skydive_agent.actions.executor import DryRunExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, VADConfig
from skydive_agent.llm.client import LLMCallResult


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), (30, 36, 48)).save(buf, format="JPEG", quality=60)
    return buf.getvalue()


@pytest.mark.parametrize("asr_has_started", [True, False])
def test_stop_invalidates_queued_and_inflight_utterances(tmp_path, asr_has_started):
    async def check():
        entered = asyncio.Event()

        class SlowASR:
            async def transcribe(self, *_args):
                entered.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    return SimpleNamespace(text="synthetic request", elapsed_ms=10.0)

        cfg = AppConfig(
            vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True)
        )
        cfg.context.runs_dir = str(tmp_path)
        runtime = SkyDiveRuntime(cfg, llm=object(), asr=SlowASR())
        session = SkydiveAppSession(None, runtime)
        session._start_task = AsyncMock()
        session.emit = AsyncMock()
        session._ptt_audio.extend(b"queued")
        session._spawn_asr_job(b"synthetic pcm")
        (task,) = session._asr_tasks
        if asr_has_started:
            await entered.wait()
        await session.handle_json(
            json.dumps({"type": "computer.input.nack", "data": {"scope": "user"}})
        )
        await asyncio.wait_for(
            asyncio.gather(task, return_exceptions=True), timeout=0.5
        )
        session._start_task.assert_not_awaited()
        assert not session._ptt_audio
        assert not session._asr_tasks
        assert session.live_on

    asyncio.run(check())


class GatedLLM:
    """Delay the first click until the test has muted, stopped or queued a follow-up."""

    def __init__(self):
        self.last_usage = {}
        self.last_ttft_ms = 5.0
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def stream_fast_action(self, messages):
        self.calls += 1
        self.entered.set()
        await self.release.wait()
        yield 'click 10 20\ndone "finished"\n'

    async def reflect_low_thinking(self, messages):
        return LLMCallResult(
            content='{"task_completed":true,"should_continue":false,"next_action_plan":""}'
        )


def _session(tmp_path):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        agent=AgentConfig(
            dry_run=True, early_action_on_partial=True, post_action_settle_ms=0
        ),
    )
    cfg.context.runs_dir = str(tmp_path)
    session = SkydiveAppSession(
        None, SkyDiveRuntime(cfg, llm=GatedLLM(), asr=MockASR())
    )
    session.emit = AsyncMock()
    session.runtime.executor = DryRunExecutor()
    session.runtime.update_frame(_jpeg(), 320, 180, label="screen")
    return session


@pytest.mark.parametrize("stop", ["live.stop", "computer.input.nack"])
@pytest.mark.parametrize("during_handoff", [False, True])
def test_stop_discards_speculative_and_queued_clicks(tmp_path, stop, during_handoff):
    async def check():
        session = _session(tmp_path)
        rt = session.runtime
        first = await rt.submit_partial_speech("click the first button")
        assert first["status"] == "early_started"
        await asyncio.wait_for(rt.llm.entered.wait(), 2)
        queued = await rt.submit_partial_speech("click the second button")
        assert queued["status"] == "queued"

        if during_handoff:
            # Let the first action finish, but hold the next between scheduling and submission.
            gate = asyncio.Event()
            submit = rt.submit_partial_speech

            async def gated_submit(text, **kwargs):
                await gate.wait()
                return await submit(text, **kwargs)

            rt.submit_partial_speech = gated_submit
            rt.llm.release.set()
            await rt._active_task
            requeue = rt._partial_requeue_task
            assert requeue is not None and not requeue.done()
            assert rt.executor.executed[0].verb == "click"
        before = list(rt.executor.executed)
        await session.handle_json(json.dumps({"type": stop, "data": {}}))
        rt.llm.release.set()
        if during_handoff:
            gate.set()
            await asyncio.gather(requeue, return_exceptions=True)
            assert requeue.cancelled()
        else:
            assert not before
        assert rt.is_idle
        assert rt.llm.calls == 1
        assert rt.executor.executed == before
        assert rt._pending_partial_text is None
        await rt.aclose()
        await session.base_runtime.aclose()

    asyncio.run(check())


def test_live_stop_resumes_manual_gui_task_paused_by_speech(tmp_path):
    async def check():
        session = _session(tmp_path)
        rt = session.runtime
        await session.handle_json(
            json.dumps(
                {"type": "input.text.append", "data": {"text": "click manually"}}
            )
        )
        await asyncio.wait_for(rt.llm.entered.wait(), 2)
        active = rt._active_task
        rt.set_soft_pause(True)
        await session.handle_json(json.dumps({"type": "live.stop", "data": {}}))
        assert not session.live_on
        rt.llm.release.set()
        result = await asyncio.wait_for(active, timeout=2.0)
        assert result["status"] == "completed"
        assert [cmd.verb for cmd in rt.executor.executed] == ["click", "done"]
        await rt.aclose()
        await session.base_runtime.aclose()

    asyncio.run(check())
