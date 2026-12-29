"""Stream a single response into the executor, capturing the last acknowledged GUI action."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..actions.parser import LineActionParser
from ..types import ActionCommand, ActionResult, ScreenFrame

if TYPE_CHECKING:
    from .runtime import SkyDiveRuntime

_OVERLAY_VERBS = frozenset({"pen", "marker", "label", "caption", "clear"})
_EARLY_PARTIAL_SAFE_VERBS = _OVERLAY_VERBS | frozenset(
    {
        "say",
        "open_app",
        "open_url",
        "move",
        "click",
        "double_click",
        "scroll",
        "wait",
        "noop",
    }
)

_NON_GUI_VERBS = _OVERLAY_VERBS | {"say", "done", "noop", "escalate"}


@dataclass
class ActionStream:
    """One worker consumes complete lines while the model is still generating tokens."""

    rt: SkyDiveRuntime
    step: int
    quick: bool
    early_partial: bool
    prior_open: tuple[str, float, asyncio.Future[ActionResult | None]] | None
    model_frame: ScreenFrame | None = None
    step_results: list[ActionResult] = field(default_factory=list, init=False)
    raw_action_text: str = field(default="", init=False)
    fast_usage: dict[str, Any] = field(default_factory=dict, init=False)
    ttft_ms: float | None = field(default=None, init=False)
    _capture: asyncio.Task[tuple[ScreenFrame | None, bool]] | None = field(
        default=None, init=False
    )

    async def execute(
        self, messages: list[dict[str, Any]], instant: ActionCommand | None
    ) -> None:
        queue: asyncio.Queue[ActionCommand | None] = asyncio.Queue()
        worker = asyncio.create_task(self._executor_worker(queue))
        try:
            if instant is not None:
                self.raw_action_text = instant.raw
                queue.put_nowait(instant)
            else:
                self.raw_action_text = await self._stream_commands(messages, queue)
            queue.put_nowait(None)
            await worker
        except BaseException:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await self.cancel_capture()
            raise

        self.fast_usage = {} if instant else dict(self.rt.llm.last_usage)
        self.ttft_ms = 0.0 if instant else self.rt.llm.last_ttft_ms

    async def _stream_commands(
        self, messages: list[dict[str, Any]], queue: asyncio.Queue[ActionCommand | None]
    ) -> str:
        parser = LineActionParser()
        chunks: list[str] = []
        async for delta in self.rt.llm.stream_fast_action(messages):
            if self.rt._cancel_event.is_set():
                break
            chunks.append(delta)
            for command in parser.feed(delta):
                queue.put_nowait(command)
        if not self.rt._cancel_event.is_set():
            for command in parser.flush():
                queue.put_nowait(command)
        return "".join(chunks).strip() or "noop"

    async def _executor_worker(
        self, command_queue: asyncio.Queue[ActionCommand | None]
    ) -> None:
        step = self.step
        rt = self.rt
        while True:
            command = await command_queue.get()
            if command is None:
                return
            if not rt._resume_event.is_set():
                try:
                    await asyncio.wait_for(rt._resume_event.wait(), timeout=6.0)
                except TimeoutError:
                    rt._resume_event.set()
            if rt._cancel_event.is_set():
                continue
            if (
                self.early_partial
                and command.verb.lower() not in _EARLY_PARTIAL_SAFE_VERBS
            ):
                self.step_results.append(
                    ActionResult(
                        command=command,
                        ok=True,
                        error="deferred_until_final_speech",
                        elapsed_ms=0.0,
                        simulated=True,
                    )
                )
                continue
            if await self._reuse_inflight_shortcut(command):
                continue

            await rt._emit(
                "action.emit",
                step=step,
                raw=command.raw,
                verb=command.verb,
                args=command.args,
            )
            if command.verb == "wait":
                result = await self._perform_wait(command)
            else:
                overlap = self.quick and command.verb not in _NON_GUI_VERBS
                if overlap:
                    await self.cancel_capture()
                # A capture during generation must not retarget a queued action.
                result = await rt.executor.execute(command, self.model_frame)
                if overlap:
                    self._capture = asyncio.create_task(
                        self._capture_after_settle(time.monotonic())
                    )
            self.step_results.append(result)
            await rt._emit("action.result", step=step, **result.to_dict())
            if command.verb == "say" and str(command.args.get("text", "")).strip():
                await rt._emit(
                    "assistant.reply",
                    step=step,
                    source="fast",
                    text=str(command.args["text"]).strip(),
                )

    async def _reuse_inflight_shortcut(self, command: ActionCommand) -> bool:
        if not (
            self.prior_open
            and self.prior_open[0] == command.raw.lower()
            and time.monotonic() - self.prior_open[1] < 5
        ):
            return False
        # A partial may still be waiting for LaunchServices. Never issue
        # a duplicate open while that acknowledgement is in flight.
        previous = await asyncio.wait_for(asyncio.shield(self.prior_open[2]), timeout=5)
        if not previous or not self.rt._same_shortcut_command(
            command, previous.command
        ):
            return False
        self.step_results.append(previous)
        await self.rt._emit("action.reused", step=self.step, **previous.to_dict())
        return True

    async def _perform_wait(self, command: ActionCommand) -> ActionResult:
        rt = self.rt
        started = time.perf_counter()
        wait_ms = max(50, min(int(command.args.get("ms", 500)), 2500))
        if not rt._live_speech_event.is_set() and not rt._cancel_event.is_set():
            if not rt._live_stream_frames and not rt._live_stream_notes:
                rt._live_stream_event.clear()
                await self._wait_for_event(rt._live_stream_event, wait_ms / 1000.0)
                remaining = (wait_ms / 1000.0) - (time.perf_counter() - started)
                if (
                    not rt._live_speech_event.is_set()
                    and rt._live_stream_frames
                    and remaining > 0.04
                ):
                    await self._wait_for_event(
                        rt._live_speech_event, min(0.18, remaining)
                    )
            elif rt._live_stream_frames:
                await self._wait_for_event(
                    rt._live_speech_event, min(wait_ms, 550) / 1000.0
                )
        return ActionResult(
            command=command,
            ok=True,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    @staticmethod
    async def _wait_for_event(event: asyncio.Event, timeout_s: float) -> None:
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout_s)
        except TimeoutError:
            pass

    async def _capture_after_settle(
        self, acknowledgement_time: float
    ) -> tuple[ScreenFrame | None, bool]:
        delay = self.rt.cfg.agent.post_action_settle_ms / 1000.0 - (
            time.monotonic() - acknowledgement_time
        )
        if delay > 0:
            await asyncio.sleep(delay)
        return await self.rt._capture_post_action_frame(
            f"after_step_{self.step}", fresh_after=time.time(), overlap_timeout=True
        )

    async def cancel_capture(self) -> None:
        if self._capture is not None:
            self._capture.cancel()
            await asyncio.gather(self._capture, return_exceptions=True)
            self._capture = None

    async def observe(self, *, pure_wait: bool) -> tuple[ScreenFrame | None, bool]:
        """Wait for the latest GUI action to settle, or use live motion for a wait."""
        rt = self.rt
        label = f"after_step_{self.step}"
        if pure_wait:
            if rt._live_stream_frames:
                return None, True
            return await asyncio.to_thread(rt._capture_if_enabled, label), True

        if self._capture is not None:
            frame, fresh = await self._capture
            self._capture = None
            # Long streaming tails can age the capture taken on acknowledgement.
            if not fresh or frame is None or time.time() - frame.ts <= 0.5:
                return frame, fresh
        elif rt.cfg.agent.post_action_settle_ms > 0 and not rt.cfg.agent.dry_run:
            await asyncio.sleep(rt.cfg.agent.post_action_settle_ms / 1000.0)

        if rt._cancel_event.is_set():
            return None, False
        return await rt._capture_post_action_frame(
            label, fresh_after=time.time(), overlap_timeout=self.quick
        )
