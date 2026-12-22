from __future__ import annotations

import asyncio
import json

import pytest

import skydive_agent.agent.runtime as runtime_module
from skydive_agent.actions.executor import DryRunExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.config import AgentConfig, AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.llm import company_responses
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.types import ActionResult

BRIDGE = company_responses.BASE
OPEN_LARK = "打开飞书"


class ScriptedLLM:
    def __init__(self, events, chunks=('say "已经打开飞书。"\n', 'done "完成"\n')):
        self.events = events
        self.chunks = list(chunks)
        self.fast_calls = []
        self.reflect_calls = []
        self.last_usage = {}
        self.last_ttft_ms = 1.0

    async def stream_fast_action(self, messages):
        self.fast_calls.append(messages)
        self.events.append(("fast", len(self.fast_calls)))
        for chunk in self.chunks:
            yield chunk

    async def reflect_low_thinking(self, messages) -> LLMCallResult:
        self.reflect_calls.append(messages)
        self.events.append(("reflect", len(self.reflect_calls)))
        return LLMCallResult(
            content=json.dumps({
                "task_completed": True,
                "should_continue": False,
                "next_action_plan": "",
                "reason": "verified",
                "confidence": 0.99,
            }),
            elapsed_ms=2.0,
            usage={"prompt_tokens": 25},
        )

    async def aclose(self):
        return None


class RecordingExecutor:
    def __init__(self, events, *, fail_open_app=False, fail_first_open_app=False):
        self.events = events
        self.fail_open_app = fail_open_app
        self.fail_first_open_app = fail_first_open_app
        self.commands = []
        self.open_app_calls = 0

    async def execute(self, cmd, frame):
        self.commands.append(cmd)
        app = str(cmd.args.get("text", ""))
        self.events.append(("execute", cmd.verb.lower(), app))
        failed = False
        if cmd.verb.lower() == "open_app":
            self.open_app_calls += 1
            failed = self.fail_open_app or (
                self.fail_first_open_app and self.open_app_calls == 1
            )
        return ActionResult(
            command=cmd,
            ok=not failed,
            error=f"{cmd.verb} failed" if failed else None,
            elapsed_ms=0.1,
            simulated=False,
        )


@pytest.fixture(autouse=True)
def _mac_platform(monkeypatch):
    monkeypatch.setattr(runtime_module.sys, "platform", "darwin")
    monkeypatch.setattr(runtime_module, "is_frontmost", lambda name: False)


def _runtime(tmp_path, *, llm, executor, dry_run=False):
    cfg = AppConfig(
        vad=VADConfig(backend="energy"),
        agent=AgentConfig(
            dry_run=dry_run,
            auto_capture_screen=False,
            post_action_settle_ms=0,
            reflect_mode="always",
            max_steps_per_task=4,
            fast_burst_max_steps=4,
        ),
    )
    cfg.context.runs_dir = str(tmp_path / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.llm.base_url = BRIDGE
    cfg.llm.model = company_responses.MODELS[0]
    cfg.llm.company_effort = "low"
    return SkyDiveRuntime(
        cfg,
        llm=llm,
        executor=executor,
        history=HistoryStore(cfg.context.runs_dir, session_id="shortcut-test"),
    )


async def _submit_and_close(rt, text, *, source="text"):
    try:
        return await rt.submit_text(text, source=source, wait=True)
    finally:
        await rt.aclose()


def test_unverified_shortcut_runs_locally_then_reflects_without_second_action(tmp_path):
    events = []
    llm = ScriptedLLM(events)
    executor = RecordingExecutor(events)
    rt = _runtime(tmp_path, llm=llm, executor=executor)

    result = asyncio.run(_submit_and_close(rt, OPEN_LARK))

    assert result["status"] == "completed"
    assert events[0] == ("execute", "open_app", "Lark")
    assert executor.open_app_calls == 1
    assert result["steps"][0]["actions"][0]["verb"] == "open_app"
    assert result["steps"][0]["actions"][0]["args"] == {"text": "Lark"}
    assert result["steps"][0]["fast_ttft_ms"] == 0.0
    assert result["steps"][0]["fast_usage"] == {}
    assert llm.fast_calls == []
    # The local action's GUI history must not be hidden by a later low-effort say+done.
    assert len(llm.reflect_calls) >= 1
    assert result["last_reflection"] is not None


def test_successful_voice_partial_is_reused_without_second_open_but_still_reflects(tmp_path):
    events = []
    llm = ScriptedLLM(events)
    executor = RecordingExecutor(events)
    rt = _runtime(tmp_path, llm=llm, executor=executor)
    emitted = []
    rt.on_event(lambda event: emitted.append(event.type))

    async def run():
        try:
            partial = await rt.submit_partial_speech(OPEN_LARK, wait=True)
            assert partial["status"] == "early_acted"
            assert partial["instant"] is True
            assert executor.open_app_calls == 1
            return await rt.submit_text(OPEN_LARK, source="voice", wait=True)
        finally:
            await rt.aclose()

    result = asyncio.run(run())

    assert result["status"] == "completed"
    assert executor.open_app_calls == 1
    assert result["steps"][0]["actions"][0]["verb"] == "open_app"
    assert result["steps"][0]["actions"][0]["ok"] is True
    assert result["steps"][0]["fast_ttft_ms"] == 0.0
    assert "action.reused" in emitted
    assert len(llm.reflect_calls) >= 1
    assert result["last_reflection"] is not None


def test_failed_or_different_partial_is_not_reused(tmp_path):
    # A failed early open must not satisfy the later identical final command.
    events = []
    llm = ScriptedLLM(events)
    executor = RecordingExecutor(events, fail_first_open_app=True)
    rt = _runtime(tmp_path, llm=llm, executor=executor)

    async def failed_then_retry():
        try:
            partial = await rt.submit_partial_speech(OPEN_LARK, wait=True)
            assert partial["status"] == "early_acted"
            assert partial["actions"][0]["ok"] is False
            return await rt.submit_text(OPEN_LARK, source="voice", wait=True)
        finally:
            await rt.aclose()

    retried = asyncio.run(failed_then_retry())
    assert retried["status"] == "completed"
    assert executor.open_app_calls == 2
    assert retried["steps"][0]["actions"][0]["ok"] is True
    assert len(llm.reflect_calls) >= 1

    # A successful partial for a different app also must not satisfy this final command.
    events2 = []
    llm2 = ScriptedLLM(events2)
    executor2 = RecordingExecutor(events2)
    rt2 = _runtime(tmp_path / "mismatch", llm=llm2, executor=executor2)

    async def different_apps():
        try:
            partial = await rt2.submit_partial_speech("打开计算器", wait=True)
            assert partial["status"] == "early_acted"
            return await rt2.submit_text(OPEN_LARK, source="voice", wait=True)
        finally:
            await rt2.aclose()

    fresh = asyncio.run(different_apps())
    opened = [cmd.args["text"] for cmd in executor2.commands if cmd.verb == "open_app"]
    assert opened == ["Calculator", "Lark"]
    assert fresh["status"] == "completed"
    assert fresh["steps"][0]["actions"][0]["args"] == {"text": "Lark"}
    assert len(llm2.reflect_calls) >= 1


def test_failed_shortcut_cannot_be_reported_completed(tmp_path):
    events = []
    llm = ScriptedLLM(events)
    executor = RecordingExecutor(events, fail_open_app=True)
    rt = _runtime(tmp_path, llm=llm, executor=executor)

    result = asyncio.run(_submit_and_close(rt, OPEN_LARK))

    assert result["status"] in {"error", "paused"}
    if result["status"] == "error":
        assert result.get("error")


def test_inflight_voice_open_reused_only_once_after_foreground_check(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_module, "is_frontmost", lambda app: app == "Lark")
    events = []
    llm = ScriptedLLM(events)
    started, resume = asyncio.Event(), asyncio.Event()

    class DelayedOpen(RecordingExecutor):
        async def execute(self, cmd, frame):
            started.set()
            await resume.wait()
            return await super().execute(cmd, frame)

    executor = DelayedOpen(events)
    rt = _runtime(tmp_path, llm=llm, executor=executor)
    async def run():
        try:
            partial = asyncio.create_task(rt.submit_partial_speech(OPEN_LARK))
            await asyncio.wait_for(started.wait(), 1)
            await rt.submit_text(OPEN_LARK, source="voice", wait=False)
            await asyncio.sleep(0)
            resume.set()
            await partial
            result = await rt._active_task
            assert result["steps"][0]["verified_by"] == "macos_frontmost"
            assert executor.open_app_calls == 1
            await rt.submit_text(OPEN_LARK, source="text")
            assert executor.open_app_calls == 2
            assert not llm.fast_calls and not llm.reflect_calls
        finally:
            await rt.aclose()
    asyncio.run(run())


def test_preview_shortcut_remains_simulated_and_reports_preview(tmp_path):
    events = []
    llm = ScriptedLLM(events)
    executor = DryRunExecutor()
    rt = _runtime(tmp_path, llm=llm, executor=executor, dry_run=True)
    rt.preview_only = True

    result = asyncio.run(_submit_and_close(rt, OPEN_LARK))

    assert result["status"] == "preview"
    assert [cmd.verb for cmd in executor.executed] == ["open_app"]
    action = result["steps"][0]["actions"][0]
    assert action["simulated"] is True
    assert action["args"] == {"text": "Lark"}
    assert llm.fast_calls == []
    assert llm.reflect_calls == []


def test_ordinary_sentence_does_not_trigger_local_desktop_action(tmp_path):
    events = []
    llm = ScriptedLLM(events)
    executor = RecordingExecutor(events)
    rt = _runtime(tmp_path, llm=llm, executor=executor)

    result = asyncio.run(_submit_and_close(rt, "请介绍一下今天能看到什么"))

    assert result["status"] == "completed"
    assert executor.open_app_calls == 0
    assert all(cmd.verb != "open_app" for cmd in executor.commands)
    assert len(llm.fast_calls) == 1
    assert events[0][0] == "fast"
