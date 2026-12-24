from __future__ import annotations

import asyncio
import json

import pytest

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.config import AgentConfig, AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm import responses_bridge
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.types import ActionResult

BRIDGE = responses_bridge.BASE
GPT = responses_bridge.GPT
DEEPSEEK = responses_bridge.DEEPSEEK


class ScriptedLLM:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.fast_calls = []
        self.reflect_calls = []
        self.last_usage = {}
        self.last_ttft_ms = 1.0

    async def stream_fast_action(self, messages):
        self.fast_calls.append(messages)
        for chunk in self.chunks:
            yield chunk

    async def reflect_low_thinking(self, messages) -> LLMCallResult:
        self.reflect_calls.append(messages)
        return LLMCallResult(
            content=json.dumps({
                "task_completed": True,
                "should_continue": False,
                "next_action_plan": "",
                "reason": "verified",
                "confidence": 0.99,
            }),
            elapsed_ms=2.0,
            usage={"prompt_tokens": 20},
        )

    async def aclose(self):
        return None


class RecordingExecutor:
    def __init__(self, fail_verbs=()):
        self.fail_verbs = set(fail_verbs)
        self.commands = []

    async def execute(self, cmd, frame):
        self.commands.append(cmd)
        failed = cmd.verb.lower() in self.fail_verbs
        return ActionResult(
            command=cmd,
            ok=not failed,
            error=f"{cmd.verb} failed" if failed else None,
            elapsed_ms=0.1,
            simulated=False,
        )


def _runtime(tmp_path, *, llm, executor, model=GPT, base_url=BRIDGE, effort="low"):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        agent=AgentConfig(
            dry_run=False,
            auto_capture_screen=False,
            post_action_settle_ms=0,
            reflect_mode="always",
            max_steps_per_task=4,
            fast_burst_max_steps=4,
        ),
    )
    cfg.context.runs_dir = str(tmp_path / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.llm.base_url = base_url
    cfg.llm.model = model
    cfg.llm.bridge_effort = effort
    return SkyDiveRuntime(
        cfg,
        llm=llm,
        executor=executor,
        history=HistoryStore(cfg.context.runs_dir, session_id=f"say-{model}"),
    )


async def _submit_and_close(rt, text):
    try:
        return await rt.submit_text(text, source="text", wait=True)
    finally:
        await rt.aclose()


@pytest.mark.parametrize("model", [GPT, DEEPSEEK])
def test_bridge_low_effort_pure_say_done_skips_always_reflection(tmp_path, model):
    llm = ScriptedLLM(['say "已经准备好了。"\n', 'done "答复完成"\n'])
    executor = RecordingExecutor()
    rt = _runtime(tmp_path, llm=llm, executor=executor, model=model, effort="low")

    result = asyncio.run(_submit_and_close(rt, "请告诉我准备好了没有"))

    assert result["status"] == "completed"
    assert [cmd.verb for cmd in executor.commands] == ["say", "done"]
    assert len(llm.fast_calls) == 1
    assert llm.reflect_calls == []
    assert result["last_reflection"] is None
    assert result["steps"][0]["reflection"] is None


@pytest.mark.parametrize(
    ("label", "chunks", "fail_verbs"),
    [
        ("say_error", ['say "会失败"\n', 'done "继续"\n'], {"say"}),
        ("done_error", ['say "会成功"\n', 'done "会失败"\n'], {"done"}),
        ("gui_click", ['say "点击"\n', "click 500 500\n", 'done "完成"\n'], set()),
        ("continued_scroll", ['say "滚动"\n', "scroll 500 500 0 120\n", 'done "完成"\n'], set()),
        ("missing_done", ['say "还需要继续"\n'], set()),
    ],
)
def test_bridge_low_effort_non_qualifying_turns_still_reflect(
    tmp_path, label, chunks, fail_verbs
):
    llm = ScriptedLLM(chunks)
    executor = RecordingExecutor(fail_verbs=fail_verbs)
    rt = _runtime(tmp_path, llm=llm, executor=executor, effort="low")

    result = asyncio.run(_submit_and_close(rt, label))

    assert result["status"] == "completed"
    assert len(llm.fast_calls) == 1
    assert len(llm.reflect_calls) == 1
    assert result["last_reflection"] is not None
    assert result["steps"][-1]["reflection"] is not None


@pytest.mark.parametrize(
    ("model", "base_url", "effort"),
    [
        (GPT, BRIDGE, "medium"),
        (DEEPSEEK, BRIDGE, "high"),
        ("local-vision-model", "http://127.0.0.1:8000/v1", "low"),
    ],
)
def test_non_low_or_non_bridge_pure_say_still_reflects(tmp_path, model, base_url, effort):
    llm = ScriptedLLM(['say "只说一句。"\n', 'done "完成"\n'])
    executor = RecordingExecutor()
    rt = _runtime(
        tmp_path,
        llm=llm,
        executor=executor,
        model=model,
        base_url=base_url,
        effort=effort,
    )

    result = asyncio.run(_submit_and_close(rt, "回答我"))

    assert result["status"] == "completed"
    assert [cmd.verb for cmd in executor.commands] == ["say", "done"]
    assert len(llm.fast_calls) == 1
    assert len(llm.reflect_calls) == 1
    assert result["steps"][0]["reflection"] is not None
