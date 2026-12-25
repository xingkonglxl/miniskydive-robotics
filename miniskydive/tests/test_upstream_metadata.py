from __future__ import annotations

import asyncio
import io
import json

from PIL import Image

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, ContextConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm.client import LLMCallResult


def test_history_events_have_unique_ids_and_writer_id(tmp_path):
    first = HistoryStore(tmp_path, session_id="persistent")
    second = HistoryStore(tmp_path, session_id="persistent")
    first.log_user_input("one", source="text")
    second.log_user_input("two", source="text")
    events = [
        json.loads(line)
        for line in first.events_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(events) == 2
    assert len({event["event_id"] for event in events}) == 2
    assert events[0]["writer_id"] != events[1]["writer_id"]


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 500), (30, 36, 48)).save(buf, format="JPEG", quality=60)
    return buf.getvalue()


class _SayDoneLLM:
    last_usage: dict = {}
    last_ttft_ms = 1.0

    async def stream_fast_action(self, messages):
        yield 'say "ok"\ndone "ok"\n'

    async def reflect_low_thinking(self, messages) -> LLMCallResult:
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

    async def aclose(self):
        return None


def test_task_summary_includes_total_steps(tmp_path):
    async def run():
        cfg = AppConfig(
            vad=VADConfig(backend="energy"),
            context=ContextConfig(runs_dir=str(tmp_path)),
            agent=AgentConfig(
                dry_run=True, auto_capture_screen=False, proactive_screen_watch=False
            ),
        )
        rt = SkyDiveRuntime(
            cfg,
            llm=_SayDoneLLM(),
            asr=MockASR(),
            history=HistoryStore(tmp_path, session_id="total-steps"),
        )
        rt.update_frame(_jpeg(), 800, 500, label="initial")
        result = await rt.submit_text("hi", wait=True)
        await rt.aclose()
        return result

    result = asyncio.run(run())
    assert result["status"] == "completed"
    assert result["total_steps"] == 1
    assert len(result["steps"]) == 1
