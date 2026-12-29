"""Run one user request, partial utterance, or proactive screen observation."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from ..actions.bash_tool import parse_bash_directive, run_safe_bash
from ..actions.desktop_shortcuts import match_desktop_shortcut
from ..actions.parser import match_instant_clear, parse_action_line
from ..context.history_store import parse_recall_directive
from ..types import ActionResult, ScreenFrame, format_ts
from .action_stream import (
    _EARLY_PARTIAL_SAFE_VERBS,
    _NON_GUI_VERBS,
    _OVERLAY_VERBS,
    ActionStream,
)

if TYPE_CHECKING:
    from .reflector import ReflectionReport
    from .runtime import SkyDiveRuntime


_FAST_OUTPUT = (
    "Emit exactly one GUI command, or stream the full sequence of screen overlay lines followed by done, "
    'or reply with `say "..."` + `done` (never output `noop` to a direct user request). No thinking or prose.'
)
_REPEATED_CLICK_RE = re.compile(
    r"(?:可以?|允许|需要)(?:重复|连续)(?:点按|点击|点)|(?:可|允许)连点|\b(?:may|can) click repeatedly\b",
    re.I,
)
_DISALLOW_REPEATED_CLICK_RE = re.compile(
    r"(?:不|勿|禁止|别|无需).{0,5}(?:重复|连续|连点)|\b(?:never|not|don't)\b",
    re.I,
)
_CLICK_SIGNATURE_RE = re.compile(r"click \d+ \d+(?: left)?")


def _resolution_note(frame: ScreenFrame | None, coord_space: str) -> str:
    if frame is None:
        return ""
    if coord_space == "pixel":
        return (
            f"Screenshot resolution: {frame.width}x{frame.height} pixels "
            f"(X in 0..{frame.width}, Y in 0..{frame.height}).\n"
        )
    return "Coordinates: normalized 0..1000.\n"


def _detect_cycle(signatures: list[str]) -> int:
    """Return a 1-, 2-, or 3-step cycle length, or zero when actions are unique."""
    for length in (1, 2, 3):
        if (
            len(signatures) >= 2 * length
            and signatures[-length:] == signatures[-2 * length : -length]
        ):
            return length
    return 0


def _allows_incremental_clicks(goal: str) -> bool:
    # Only defer a cycle check when the user explicitly asked for incremental clicks.
    return bool(_REPEATED_CLICK_RE.search(goal)) and not bool(
        _DISALLOW_REPEATED_CLICK_RE.search(goal)
    )


@dataclass
class _FastPrompt:
    text: str
    attach_frame: ScreenFrame | None
    attach_extra_frames: list[ScreenFrame]
    pin_turn: bool
    ephemeral_probe: bool

    @property
    def latest_frame(self) -> ScreenFrame | None:
        return self.attach_extra_frames[-1] if self.attach_extra_frames else self.attach_frame


@dataclass
class _StepOutcome:
    action: Literal["reflect", "continue", "break"]
    post_frame: ScreenFrame | None = None
    cycle_len: int = 0
    fast_gave_up_noop: bool = False


@dataclass
class _GoalState:
    incremental: bool
    acted_any: bool = False
    step: int = 0
    burst_steps: int = 0
    all_steps: list[dict[str, Any]] = field(default_factory=list)
    burst_action_results: list[ActionResult] = field(default_factory=list)
    any_gui_executed_in_task: bool = False
    any_overlay_executed_in_task: bool = False
    shortcut_failed_in_task: bool = False
    active_plan: str = ""
    pending_fast_frame: ScreenFrame | None = None
    pending_fast_summary: str = ""
    post_action_stale_note: str = ""
    recent_signatures: list[str] = field(default_factory=list)
    previous_control: tuple[int, int] | None = None
    previous_display: int = 0
    consecutive_waits: int = 0
    from_reflect: bool = False
    post_think_frames: list[ScreenFrame] = field(default_factory=list)
    final_status: str = "max_steps"


class GoalRunner:
    """Execute one goal while keeping cross-step bookkeeping out of ``runtime.py``."""

    def __init__(
        self,
        runtime: SkyDiveRuntime,
        goal: str,
        *,
        source: str,
        proactive_watch: bool = False,
        watch_frame: ScreenFrame | None = None,
        change_ratio: float = 0.0,
        early_partial: bool = False,
        prior_open: tuple[str, float, asyncio.Future[ActionResult | None]]
        | None = None,
    ) -> None:
        self.rt = runtime
        self.goal = goal
        self.source = source
        self.proactive_watch = proactive_watch
        self.watch_frame = watch_frame
        self.change_ratio = change_ratio
        self.early_partial = early_partial
        self.prior_open = prior_open

        instant_clear = (
            None if proactive_watch or early_partial else match_instant_clear(goal)
        )
        instant_shortcut = (
            None
            if proactive_watch
            or early_partial
            or instant_clear
            or not runtime._desktop_shortcut_enabled()
            else match_desktop_shortcut(goal)
        )
        self.instant_command = instant_clear or instant_shortcut
        self.instant_shortcut = instant_shortcut
        self.initial_frame: ScreenFrame | None = None
        self.state = _GoalState(incremental=_allows_incremental_clicks(goal))

    async def run(self) -> dict[str, Any]:
        try:
            await self._prepare_model_window()
            if not self.proactive_watch and not self.early_partial:
                self.state.acted_any = True
                self.rt._tasks_processed += 1
                self.rt._user_request_count += 1
                await self.rt._emit("task.started", goal=self.goal, source=self.source)
            self.initial_frame = await self._prepare_initial_frame()

            while self.state.step < self.rt.cfg.agent.max_steps_per_task:
                if self.rt._cancel_event.is_set():
                    self.state.final_status = "stopped"
                    break
                self.state.step += 1
                self.state.burst_steps += 1
                quick = self.rt._fast_gpt() and not (
                    self.early_partial or self.proactive_watch or self.instant_command
                )
                display = (
                    self.rt._display_provider() if self.rt._display_provider else 1
                )

                prompt = self._build_fast_prompt()
                action_messages, before_action = self._append_fast_prompt(prompt, quick)
                execution = ActionStream(
                    self.rt,
                    self.state.step,
                    quick=quick,
                    early_partial=self.early_partial,
                    prior_open=self.prior_open
                    if self.instant_shortcut and self.state.step == 1
                    else None,
                    model_frame=prompt.latest_frame or before_action,
                )
                try:
                    outcome = await self._run_fast_step(
                        prompt, execution, action_messages, before_action, display
                    )
                finally:
                    await execution.cancel_capture()
                if outcome.action == "continue":
                    continue
                if outcome.action == "break":
                    break

                should_continue = await self._run_reflection(
                    execution=execution,
                    post_frame=outcome.post_frame,
                    cycle_len=outcome.cycle_len,
                    fast_gave_up_noop=outcome.fast_gave_up_noop,
                )
                if not should_continue:
                    break

            return await self._finish_result()
        except Exception as exc:
            await self.rt._emit(
                "error", message=str(exc), goal=self.goal, step=self.state.step
            )
            if self.state.acted_any:
                await self.rt._emit(
                    "task.completed",
                    status="error",
                    goal=self.goal,
                    total_steps=self.state.step,
                )
            return {
                "status": "error",
                "goal": self.goal,
                "total_steps": self.state.step,
                "error": str(exc),
                "history_file": str(self.rt.history.history_path),
                "steps": self.state.all_steps,
                "context": self.rt.memory.stats(),
            }
        finally:
            if self.state.acted_any:
                self.rt.last_action_finished_at = time.monotonic()
            self.rt._state = "idle"
            self.rt._current_goal = None
            queued = self.rt._pending_partial_text
            if self.early_partial and queued and not self.rt._cancel_event.is_set():
                self.rt._pending_partial_text = None
                self.rt._partial_requeue_task = asyncio.create_task(
                    self.rt.submit_partial_speech(queued, wait=False)
                )

    async def _prepare_model_window(self) -> None:
        if self.instant_command or self.rt._server_len_checked:
            return
        self.rt._server_len_checked = True
        if not hasattr(self.rt.llm, "detect_max_model_len"):
            return
        server_len = await self.rt.llm.detect_max_model_len()  # type: ignore[attr-defined]
        effective = self.rt.memory.set_server_max_model_len(server_len)
        if server_len is not None:
            print(
                f"[CONTEXT] Configured={self.rt.cfg.context.max_tokens}, "
                f"server_max_model_len={server_len} -> effective_window={effective}",
                flush=True,
            )

    async def _prepare_initial_frame(self) -> ScreenFrame | None:
        rt = self.rt
        if self.instant_command:
            return None
        if self.proactive_watch and self.watch_frame is not None:
            compact = rt._downscale_frame(self.watch_frame, rt.cfg.agent.watch_max_edge)
            rt._frame_seq += 1
            compact = replace(compact, seq=rt._frame_seq)
            initial = rt.history.save_frame(compact, label="watch")
            rt._latest_frame = initial
            return initial
        if self.early_partial:
            fresh_needed = (
                rt._latest_frame is None or (time.time() - rt._latest_frame.ts) >= 3.0
            )
            return (
                rt._latest_frame
                if not fresh_needed
                else await asyncio.to_thread(rt._capture_if_enabled, "initial")
            )
        latest = rt._latest_frame
        if (
            rt._frame_provider is None
            and not rt.cfg.agent.auto_capture_screen
            and latest is not None
        ):
            return latest
        if (
            self.source == "voice"
            and latest is not None
            and rt._last_visual_seq_seen == latest.seq
            and (time.time() - latest.ts) < 2.0
            and rt._frame_provider is not None
        ):
            candidate = await asyncio.to_thread(rt._frame_provider, rt._frame_seq + 1)
            if candidate is None:
                return await asyncio.to_thread(rt._capture_if_enabled, "initial")
            if (
                latest.display_id == candidate.display_id
                and rt._visual_diff_ratio(latest.jpeg_bytes, candidate.jpeg_bytes) < 0.015
            ):
                return latest
            return rt._store_captured_frame(candidate, "initial")
        return await asyncio.to_thread(rt._capture_if_enabled, "initial")

    def _build_fast_prompt(self) -> _FastPrompt:
        rt = self.rt
        state = self.state
        step = state.step
        attach_frame: ScreenFrame | None = None
        extra_frames: list[ScreenFrame] = []
        pin_turn = False

        if step == 1 and self.instant_command:
            text = f"[MODE: FAST_ACTION]\nUser request ({self.source}): {self.goal}"
        elif step == 1 and self.early_partial:
            attach_frame = self.initial_frame
            text = (
                f"[MODE: FAST_ACTION]\n"
                f"Timestamp: {format_ts()}\n"
                f"Trigger: partial_speech (live streaming audio + screen — user is still speaking)\n"
                f"Partial utterance so far: {self.goal}\n"
                f"{_resolution_note(attach_frame, rt.cfg.agent.coord_space)}"
                "Evaluate the live partial speech together with the current screen and ongoing conversation. "
                'If an immediate response is warranted right now, emit ONE safe action (`say "..."` for a timely reply, '
                "or a reversible prep action like `open_app`, `open_url`, `scroll`, `click`). "
                "Emit `noop` if still incomplete, nothing needs action yet, or the intent is destructive/irreversible."
            )
        elif step == 1 and self.proactive_watch:
            attach_frame = self.initial_frame
            active_watch_block = (
                "Active pending watches/tasks (keep monitoring these; do NOT repeat already-resolved alerts):\n"
                + "\n".join(f"- {item}" for item in rt._active_watch_items)
                + "\n"
                if rt._active_watch_items
                else ""
            )
            text = (
                f"[MODE: FAST_ACTION]\n"
                f"Timestamp: {format_ts()}\n"
                f"Trigger: proactive_screen_change (changed_area={self.change_ratio * 100:.1f}%)\n"
                f"{_resolution_note(attach_frame, rt.cfg.agent.coord_space)}"
                f"{active_watch_block}"
                "The screen visually changed while you are observing live. Compare this new screenshot against the previous screenshot(s) in the conversation.\n"
                'If the user asked you to monitor, watch, or report/narrate screen changes (or if an active interaction/condition calls for a response), immediately report what changed via `say "..."` (plus `done`) or take ONE action; output `noop` ONLY when no watch/narration is active and no proactive assistance is needed.'
            )
        elif step == 1 and not rt._initial_frame_recorded:
            attach_frame = self.initial_frame
            pin_turn = True
            rt._initial_frame_recorded = True
            frame_info = (
                f"Initial screenshot seq={attach_frame.seq} captured at {attach_frame.ts_str} "
                f"(archived in {rt.history.history_path})."
                if attach_frame is not None
                else f"History archived in {rt.history.history_path}."
            )
            text = (
                f"[MODE: FAST_ACTION]\n"
                f"Timestamp: {format_ts()}\n"
                f"User request ({self.source}): {self.goal}\n"
                f"{frame_info}\n"
                f"{_resolution_note(attach_frame, rt.cfg.agent.coord_space)}"
                f"Step: {step}/{rt.cfg.agent.max_steps_per_task}\n" + rt.fast_output
            )
        elif step == 1:
            attach_frame = self.initial_frame
            text = (
                f"[MODE: FAST_ACTION]\n"
                f"Timestamp: {format_ts()}\n"
                f"New user request ({self.source}): {self.goal}\n"
                f"{_resolution_note(attach_frame, rt.cfg.agent.coord_space)}"
                f"Step: {step}/{rt.cfg.agent.max_steps_per_task}\n" + rt.fast_output
            )
        elif not state.from_reflect:
            text, attach_frame, extra_frames = self._build_fast_continuation_prompt(
                step
            )
        else:
            text, attach_frame, extra_frames = self._build_post_reflect_prompt(step)

        state.post_action_stale_note = ""
        return _FastPrompt(
            text=text,
            attach_frame=attach_frame,
            attach_extra_frames=extra_frames,
            pin_turn=pin_turn,
            ephemeral_probe=step == 1 and (self.proactive_watch or self.early_partial),
        )

    def _build_fast_continuation_prompt(
        self, step: int
    ) -> tuple[str, ScreenFrame | None, list[ScreenFrame]]:
        rt = self.rt
        state = self.state
        live_frames = rt._drain_live_frames(
            label=f"live_step_{step}",
            min_ts=state.pending_fast_frame.ts
            if state.pending_fast_frame is not None
            else None,
        )
        if state.pending_fast_frame is not None:
            live_frames = [
                frame
                for frame in live_frames
                if frame.seq != state.pending_fast_frame.seq
            ]
            live_frames.append(state.pending_fast_frame)
            live_frames.sort(key=lambda frame: (frame.ts, frame.seq))
        state.pending_fast_frame = None

        attach_frame: ScreenFrame | None = None
        extra_frames: list[ScreenFrame] = []
        motion_note = ""
        if len(live_frames) >= 2:
            attach_frame, extra_frames = rt._sample_motion_frames(
                live_frames, max_frames=5
            )
            shown_frames = ([attach_frame] if attach_frame else []) + extra_frames
            seq_desc = " -> ".join(
                f"seq={frame.seq}@{frame.ts_str}" for frame in shown_frames
            )
            motion_note = (
                f"Motion sequence attached ({len(shown_frames)} chronological frames: {seq_desc}; "
                "the last attached image is the current live screen).\n"
            )
        elif len(live_frames) == 1:
            attach_frame = live_frames[0]

        stream_notes = self._drain_live_notes("Live stream updates")
        plan_line = (
            f"Active plan from planner: {state.active_plan}\n"
            if state.active_plan
            else ""
        )
        resolution_frame = extra_frames[-1] if extra_frames else attach_frame
        text = (
            f"[MODE: FAST_ACTION]\n"
            f"Timestamp: {format_ts()}\n"
            f"Goal: {self.goal}\n"
            f"{_resolution_note(resolution_frame, rt.cfg.agent.coord_space)}"
            f"Step: {step}/{rt.cfg.agent.max_steps_per_task} "
            f"(fast {state.burst_steps}/{rt.cfg.agent.fast_burst_max_steps})\n"
            f"Previous action: {state.pending_fast_summary}\n"
            f"{motion_note}"
            f"{state.post_action_stale_note}{stream_notes}"
            f"{plan_line}"
            'Inspect the latest screenshot and stream updates. If complete, emit `done "brief summary"`. '
            + rt.fast_output
        )
        state.pending_fast_summary = ""
        return text, attach_frame, extra_frames

    def _build_post_reflect_prompt(
        self, step: int
    ) -> tuple[str, ScreenFrame | None, list[ScreenFrame]]:
        rt = self.rt
        state = self.state
        state.from_reflect = False
        for fresh in rt._drain_live_frames(label=f"after_think_{step}"):
            if (
                not state.post_think_frames
                or fresh.seq != state.post_think_frames[-1].seq
            ):
                state.post_think_frames.append(fresh)

        attach_frame: ScreenFrame | None = None
        extra_frames: list[ScreenFrame] = []
        think_update_note = ""
        if state.post_think_frames:
            attach_frame, extra_frames = rt._sample_motion_frames(
                state.post_think_frames, max_frames=5
            )
            seq_span = (
                f"seq={state.post_think_frames[0].seq}..{state.post_think_frames[-1].seq}"
                if len(state.post_think_frames) > 1
                else f"seq={state.post_think_frames[-1].seq}"
            )
            think_update_note = (
                f"Live screen updated while planning ({len(state.post_think_frames)} frame(s) archived: {seq_span}). "
                "Verify the latest live screenshot below before acting (re-ground coordinates or adapt if the scene moved).\n"
            )
            state.post_think_frames = []

        stream_notes = self._drain_live_notes("Live stream updates during planning")
        resolution_frame = extra_frames[-1] if extra_frames else attach_frame
        text = (
            f"[MODE: FAST_ACTION]\n"
            f"Timestamp: {format_ts()}\n"
            f"Goal: {self.goal}\n"
            f"{_resolution_note(resolution_frame, rt.cfg.agent.coord_space)}"
            f"Step: {step}/{rt.cfg.agent.max_steps_per_task}\n"
            f"{think_update_note}"
            f"{state.post_action_stale_note}{stream_notes}"
            f"Execute the planner's next_action_plan: {state.active_plan}"
            "\n" + rt.fast_output
        )
        return text, attach_frame, extra_frames

    def _store_prompt(self, prompt: _FastPrompt) -> None:
        if self.rt.memory.append_user(
            prompt.text,
            frame=prompt.attach_frame,
            extra_frames=prompt.attach_extra_frames or None,
            tag="initial_fast_action"
            if prompt.pin_turn
            else f"fast_prompt_step_{self.state.step}",
            pinned=prompt.pin_turn,
        ):
            self._log_eviction()

    def _drain_live_notes(self, title: str) -> str:
        rt = self.rt
        notes = (
            f"{title}:\n- " + "\n- ".join(rt._live_stream_notes) + "\n"
            if rt._live_stream_notes
            else ""
        )
        rt._live_stream_notes.clear()
        rt._live_speech_event.clear()
        return notes

    def _log_eviction(self) -> None:
        stats = self.rt.memory.stats()
        self.rt.history.log_eviction(
            stats["evicted_turns"], stats["kept_turns"], stats["estimated_tokens"]
        )

    def _append_fast_prompt(
        self, prompt: _FastPrompt, quick: bool
    ) -> tuple[list[dict[str, Any]], ScreenFrame | None]:
        rt = self.rt
        if prompt.latest_frame is not None:
            rt._last_visual_seq_seen = prompt.latest_frame.seq
        if prompt.ephemeral_probe:
            messages = rt.memory.messages_with_ephemeral_user(
                prompt.text,
                frame=prompt.attach_frame,
                extra_frames=prompt.attach_extra_frames or None,
            )
        else:
            self._store_prompt(prompt)
            messages = (
                rt.memory.messages(image_limit=2) if quick else rt.memory.messages()
            )
        return messages, rt._latest_frame

    async def _run_fast_step(
        self,
        prompt: _FastPrompt,
        execution: ActionStream,
        messages: list[dict[str, Any]],
        before_action: ScreenFrame | None,
        display: int,
    ) -> _StepOutcome:
        rt = self.rt
        step = self.state.step
        step_results = execution.step_results
        try:
            await execution.execute(
                messages, self.instant_command if step == 1 else None
            )
        except BaseException:
            # Preserve already executed lines so the append-only cache and action state stay intact.
            executed_lines = [
                result.command.raw
                for result in step_results
                if result.command.verb != "noop"
            ]
            partial_reply = (
                "\n".join(executed_lines) + "\n# interrupted by user"
                if executed_lines
                else "# interrupted by user before any action executed"
            )
            rt.history.log_actions(
                step, partial_reply, step_results, ttft_ms=rt.llm.last_ttft_ms
            )
            if not prompt.ephemeral_probe or executed_lines:
                if prompt.ephemeral_probe:
                    self._store_prompt(prompt)
                rt.memory.append_assistant(
                    partial_reply, tag=f"fast_interrupted_step_{step}"
                )
            raise

        if rt._cancel_event.is_set():
            await execution.cancel_capture()
            self.state.final_status = "stopped"
            return _StepOutcome("break")

        rt.memory.record_usage(execution.fast_usage)
        rt.history.log_actions(
            step, execution.raw_action_text, step_results, ttft_ms=execution.ttft_ms
        )
        return await self._process_fast_step(prompt, execution, before_action, display)

    async def _process_fast_step(
        self,
        prompt: _FastPrompt,
        execution: ActionStream,
        before_action: ScreenFrame | None,
        display: int,
    ) -> _StepOutcome:
        rt = self.rt
        state = self.state
        step = state.step
        step_results = execution.step_results

        if self.early_partial:
            return await self._finish_early_partial(prompt, execution)

        step_verbs = {result.command.verb for result in step_results}
        has_real_action = bool(step_verbs - {"noop"})
        if self.proactive_watch and step == 1 and not has_real_action:
            state.final_status = "noop"
            self._append_step(execution)
            return _StepOutcome("break")

        if prompt.ephemeral_probe:
            self._store_prompt(prompt)
        rt.memory.append_assistant(
            execution.raw_action_text, tag=f"fast_reply_step_{step}"
        )

        if self.proactive_watch and step == 1:
            state.acted_any = True
            rt._state = "running"
            rt._tasks_processed += 1
            first_summary = next(
                result.command.raw
                for result in step_results
                if result.command.verb != "noop"
            )
            await rt._emit(
                "task.started",
                goal=f"[Proactive] {first_summary[:80]}",
                source="screen_watch",
            )

        had_gui_action = not step_verbs.issubset(_NON_GUI_VERBS)
        self._update_shortcut_failure(step, step_results)
        if self._should_stop_for_preview(step_results):
            self._append_step(execution)
            state.final_status = "preview"
            return _StepOutcome("break")
        if (
            step == 1
            and self.instant_shortcut
            and rt._verified_shortcut(self.instant_shortcut, step_results)
        ):
            self._append_step(execution, verified_by="macos_frontmost")
            state.final_status = "completed"
            return _StepOutcome("break")

        had_overlay = not step_verbs.isdisjoint(_OVERLAY_VERBS)
        state.any_overlay_executed_in_task |= had_overlay
        is_pure_wait = step_verbs == {"wait"}
        fast_escalated = "escalate" in step_verbs
        fast_emitted_done = "done" in step_verbs
        state.any_gui_executed_in_task |= had_gui_action

        raw_post, post_frame_fresh = (
            await execution.observe(pure_wait=is_pure_wait)
            if had_gui_action
            else (None, True)
        )
        post_frame = raw_post
        if rt._cancel_event.is_set():
            state.final_status = "stopped"
            return _StepOutcome("break")
        if not post_frame_fresh:
            state.post_action_stale_note = (
                "IMPORTANT: the post-action screenshot above could NOT be confirmed as fresh "
                "(screen stream lagged behind your last action). Do NOT blindly repeat a toggle action "
                "such as pressing space or clicking play/pause; emit `wait 600` and re-check first.\n"
            )
        marker_point: tuple[int, int] | None = None
        if post_frame is not None and not is_pure_wait:
            post_frame, marker_point = rt._annotate_pointer_marker(
                post_frame, step_results, coord_space=rt.cfg.agent.coord_space
            )
        state.burst_action_results.extend(step_results)

        cycle_len, repeated_same_action = await self._update_repetition_state(
            execution,
            prompt,
            raw_post,
            before_action,
            post_frame_fresh,
            display,
            marker_point,
            had_gui_action=had_gui_action,
            is_pure_wait=is_pure_wait,
        )
        at_burst_cap = state.burst_steps >= max(1, rt.cfg.agent.fast_burst_max_steps)
        fast_stopped = (
            not had_gui_action
            or (self.instant_shortcut is not None and step == 1)
            or fast_emitted_done
            or fast_escalated
            or repeated_same_action
            or at_burst_cap
            or step >= rt.cfg.agent.max_steps_per_task
        )
        if not fast_stopped:
            state.pending_fast_frame = post_frame
            summary = "; ".join(
                f"{result.command.raw} -> {'OK' if result.ok else f'ERR({result.error})'}"
                for result in step_results
            )
            if marker_point is not None:
                summary += f" (red crosshair marks exact landing point {marker_point[0]}, {marker_point[1]})"
            state.pending_fast_summary = summary
            self._append_step(execution)
            return _StepOutcome("continue")

        had_error = any(not result.ok for result in state.burst_action_results)
        fast_gave_up_noop = (not has_real_action) and not self.proactive_watch
        low_effort_pure_say = (
            not self.proactive_watch
            and step == 1
            and rt._is_low_effort_pure_say(step_results)
        )
        needs_reflect = (
            (rt.cfg.agent.reflect_mode.lower() == "always" and not low_effort_pure_say)
            or state.any_gui_executed_in_task
            or fast_escalated
            or fast_gave_up_noop
            or had_error
            or repeated_same_action
            or (at_burst_cap and not fast_emitted_done)
            or not step_results
        )
        if (
            state.any_overlay_executed_in_task
            and not state.any_gui_executed_in_task
            and not had_error
            and not fast_escalated
            and (fast_emitted_done or had_overlay)
        ):
            needs_reflect = False

        if (
            self.proactive_watch
            and has_real_action
            and not state.any_gui_executed_in_task
            and not had_error
            and not fast_escalated
        ):
            await self._cleanup_proactive_watch(step, step_results)
            needs_reflect = False

        if not needs_reflect:
            self._append_step(execution)
            state.final_status = "completed"
            return _StepOutcome("break")
        return _StepOutcome(
            "reflect",
            post_frame=post_frame,
            cycle_len=cycle_len,
            fast_gave_up_noop=fast_gave_up_noop,
        )

    async def _finish_early_partial(
        self, prompt: _FastPrompt, execution: ActionStream
    ) -> _StepOutcome:
        rt = self.rt
        state = self.state
        step_results = execution.step_results
        executed_safe = [
            result
            for result in step_results
            if result.command.verb.lower() in _EARLY_PARTIAL_SAFE_VERBS
            and result.command.verb.lower() != "noop"
            and not result.error
        ]
        if executed_safe:
            self._store_prompt(prompt)
            rt.memory.append_assistant(
                execution.raw_action_text, tag=f"fast_reply_step_{state.step}"
            )
            state.acted_any = True
            if any(
                result.command.verb not in _OVERLAY_VERBS for result in executed_safe
            ):
                if rt.cfg.agent.post_action_settle_ms > 0 and not rt.cfg.agent.dry_run:
                    await asyncio.sleep(rt.cfg.agent.post_action_settle_ms / 1000.0)
                if all(result.command.verb == "wait" for result in executed_safe):
                    rt._capture_if_enabled("after_early_action")
                else:
                    await rt._capture_post_action_frame(
                        "after_early_action", fresh_after=time.time()
                    )
            state.final_status = "early_acted"
        else:
            state.final_status = "early_noop"
        self._append_step(execution)
        return _StepOutcome("break")

    def _append_step(
        self,
        execution: ActionStream,
        report: ReflectionReport | None = None,
        *,
        verified_by: str | None = None,
    ) -> None:
        ttft = execution.ttft_ms
        entry: dict[str, Any] = {
            "step": self.state.step,
            "fast_ttft_ms": round(ttft, 1) if ttft is not None else None,
            "fast_usage": execution.fast_usage,
            "actions": [result.to_dict() for result in execution.step_results],
            "reflection": report.decision.model_dump() if report else None,
        }
        if report:
            entry["reflection_elapsed_ms"] = round(report.elapsed_ms, 1)
            entry["reflection_usage"] = report.usage
        if verified_by:
            entry["verified_by"] = verified_by
        self.state.all_steps.append(entry)

    def _update_shortcut_failure(
        self, step: int, step_results: list[ActionResult]
    ) -> None:
        shortcut = self.instant_shortcut
        if shortcut is None:
            return
        if step == 1:
            self.state.shortcut_failed_in_task = any(
                result.command.verb == "open_app" and not result.ok
                for result in step_results
            )
            return
        if not self.state.shortcut_failed_in_task:
            return
        if any(
            result.ok
            and not result.simulated
            and self.rt._same_shortcut_command(shortcut, result.command)
            for result in step_results
        ):
            self.state.shortcut_failed_in_task = False

    def _should_stop_for_preview(self, step_results: list[ActionResult]) -> bool:
        return (
            self.rt.preview_only
            and self.rt.cfg.agent.dry_run
            and any(
                result.simulated
                and result.ok
                and result.command.verb not in ("done", "noop", "escalate", "wait")
                for result in step_results
            )
        )

    async def _update_repetition_state(
        self,
        execution: ActionStream,
        prompt: _FastPrompt,
        raw_post: ScreenFrame | None,
        before_action: ScreenFrame | None,
        post_frame_fresh: bool,
        display: int,
        marker_point: tuple[int, int] | None,
        *,
        had_gui_action: bool,
        is_pure_wait: bool,
    ) -> tuple[int, bool]:
        rt = self.rt
        state = self.state
        had_live_motion = bool(prompt.attach_extra_frames)
        if is_pure_wait:
            state.previous_control = None
            state.consecutive_waits += 1
            has_motion = had_live_motion or bool(rt._live_stream_frames)
            wait_cap = 16 if has_motion else 8
            repeated_same_action = state.consecutive_waits >= wait_cap
            if (
                (has_motion or (prompt.attach_frame is not None and state.step > 1))
                and state.burst_steps >= rt.cfg.agent.fast_burst_max_steps - 1
                and not repeated_same_action
            ):
                state.burst_steps = max(1, rt.cfg.agent.fast_burst_max_steps - 2)
            return 0, repeated_same_action

        state.consecutive_waits = 0
        step_results = execution.step_results
        step_signature = "|".join(
            result.command.raw.strip().lower() for result in step_results
        )
        if had_gui_action and step_signature:
            state.recent_signatures.append(step_signature)
            if len(state.recent_signatures) > 8:
                state.recent_signatures = state.recent_signatures[-8:]
        cycle_len = _detect_cycle(state.recent_signatures) if had_gui_action else 0
        control = None
        if (
            execution.quick
            and state.incremental
            and rt.cfg.agent.coord_space == "pixel"
            and rt._fresh_frame_provider is not None
            and post_frame_fresh
            and raw_post is not None
            and before_action is not None
            and not had_live_motion
            and not rt._live_stream_notes
            and not rt._live_speech_event.is_set()
            and rt._resume_event.is_set()
            and display
            and (not rt._display_provider or rt._display_provider() == display)
            and len(step_results) == 1
            and step_results[0].ok
            and not step_results[0].simulated
            and not step_results[0].error
            and _CLICK_SIGNATURE_RE.fullmatch(step_signature)
        ):
            control = marker_point
        if (
            cycle_len == 1
            and control
            and control == state.previous_control
            and display == state.previous_display
            and state.recent_signatures[-3:] != [step_signature] * 3
            and not any(
                not result.ok or result.simulated
                for result in state.burst_action_results
            )
            and await asyncio.to_thread(
                rt._changed_around_fixed_control, before_action, raw_post, *control
            )
        ):
            cycle_len = 0
            await rt._emit(
                "action.progress", step=state.step, reason="visible_increment"
            )
        state.previous_control, state.previous_display = control, display
        return cycle_len, cycle_len > 0

    async def _cleanup_proactive_watch(
        self, step: int, step_results: list[ActionResult]
    ) -> None:
        rt = self.rt
        spoken_lines = [
            str(result.command.args.get("text", "")).strip()
            for result in step_results
            if result.command.verb == "say"
            and str(result.command.args.get("text", "")).strip()
        ]
        if not spoken_lines or rt._user_request_count <= 0 or rt._cancel_event.is_set():
            return
        cleanup = await rt.reflector.cleanup_proactive_state(
            spoken_summary="\n".join(spoken_lines),
            current_watches=list(rt._active_watch_items),
            memory=rt.memory,
            step=step,
        )
        rt._active_watch_items = (
            list(cleanup.remaining_active_watches)
            if cleanup.should_keep_watching
            else []
        )
        await rt._emit(
            "reflection.state_cleanup",
            step=step,
            resolved_items=cleanup.resolved_items,
            remaining_active_watches=list(rt._active_watch_items),
            should_keep_watching=cleanup.should_keep_watching,
            elapsed_ms=round(cleanup.elapsed_ms, 1),
        )

    async def _run_reflection(
        self,
        *,
        execution: ActionStream,
        post_frame: ScreenFrame | None,
        cycle_len: int,
        fast_gave_up_noop: bool,
    ) -> bool:
        rt = self.rt
        state = self.state
        step = state.step
        if cycle_len > 0:
            loop_note = (
                f"Fast executor entered a {cycle_len}-step repeating loop "
                f"({' -> '.join(state.recent_signatures[-cycle_len:])}). "
                "Abandon this failing sequence and choose a completely different strategy toward the main goal."
            )
        elif state.consecutive_waits >= 6:
            loop_note = (
                f"Fast executor waited {state.consecutive_waits} consecutive steps without acting. "
                "Check the latest screen state and decide whether to act now or conclude."
            )
        elif fast_gave_up_noop:
            loop_note = (
                "Fast executor emitted `noop` without answering or acting on the user's direct request. "
                "Do not leave a user request unanswered: set task_completed=false, should_continue=true, "
                'and instruct the fast executor to reply via `say "..."` + `done` or perform the requested action.'
            )
        else:
            loop_note = ""

        if post_frame is None and rt._live_stream_frames:
            drained = rt._drain_live_frames(label=f"pre_reflect_{step}")
            if drained:
                post_frame = drained[-1]

        captured_frames: list[ScreenFrame] = []
        stop_recording = asyncio.Event()
        recorder = asyncio.create_task(
            self._record_frames_during_think(stop_recording, captured_frames)
        )
        try:
            await rt._emit("reflection.started", step=step)
            report = await rt.reflector.evaluate(
                coord_space=rt.cfg.agent.coord_space,
                goal=self.goal,
                step=step,
                action_results=state.burst_action_results,
                memory=rt.memory,
                post_action_frame=post_frame,
                history_path=str(rt.history.history_path),
                loop_note=loop_note,
                frame_warning=state.post_action_stale_note,
                history_bounds=rt.history.time_bounds(),
                session_index=rt.history.session_index(),
            )
            state.burst_action_results = []
            state.burst_steps = 0
            state.recent_signatures.clear()
            state.previous_control = None
            state.consecutive_waits = 0
            state.from_reflect = True
            self._log_reflection_report(step, report)
            report = await self._run_reflection_tools(step, report)
            decision = report.decision
        finally:
            stop_recording.set()
            recorder.cancel()
            await asyncio.gather(recorder, return_exceptions=True)

        if rt._live_stream_frames:
            for saved in rt._drain_live_frames(label="during_think"):
                if not captured_frames or saved.seq != captured_frames[-1].seq:
                    captured_frames.append(saved)
        elif (
            rt._frame_provider is not None
            and not decision.task_completed
            and decision.should_continue
        ):
            try:
                candidate = await asyncio.to_thread(
                    rt._frame_provider, rt._frame_seq + 1
                )
            except Exception:
                candidate = None
            if candidate is not None:
                previous = captured_frames[-1] if captured_frames else rt._latest_frame
                await self._archive_changed_thinking_frames(
                    [candidate],
                    last_frame=previous,
                    captured_frames=captured_frames,
                )
        state.post_think_frames = captured_frames

        ctx_stats = rt.memory.stats()
        await rt._emit(
            "reflection.json",
            step=step,
            decision=decision.model_dump(),
            elapsed_ms=round(report.elapsed_ms, 1),
            usage=report.usage,
            has_reasoning=bool(report.reasoning_content),
        )
        await rt._emit("context.stats", **ctx_stats)
        self._append_step(execution, report)

        if decision.task_completed and state.shortcut_failed_in_task:
            state.final_status = "error"
            return False
        if decision.task_completed:
            await self._deliver_completed_plan(
                step, decision.next_action_plan, post_frame
            )
            state.final_status = "completed"
            return False
        if not decision.should_continue:
            state.final_status = "paused"
            return False
        if not rt.cfg.agent.allow_slow_bash and parse_bash_directive(
            decision.next_action_plan
        ):
            state.active_plan = "Shell execution is disabled. Use supported UI actions or explain the limitation via say and stop."
        else:
            state.active_plan = decision.next_action_plan
        return True

    def _log_reflection_report(self, step: int, report: ReflectionReport) -> None:
        if report.evicted_before_call:
            self._log_eviction()
        self.rt._last_reflection = report.decision
        self.rt.history.log_reflection(
            step,
            report.decision,
            elapsed_ms=report.elapsed_ms,
            reasoning_preview=report.reasoning_content,
        )

    async def _run_reflection_tools(
        self, step: int, report: ReflectionReport
    ) -> ReflectionReport:
        rt = self.rt
        decision = report.decision
        tool_rounds = 0
        max_rounds = max(1, int(rt.cfg.agent.slow_max_tool_rounds))
        while decision.should_continue and tool_rounds < max_rounds:
            recall_request = parse_recall_directive(decision.next_action_plan)
            bash_command = (
                parse_bash_directive(decision.next_action_plan)
                if recall_request is None and rt.cfg.agent.allow_slow_bash
                else None
            )
            if recall_request is None and bash_command is None:
                break
            tool_rounds += 1
            if recall_request is not None:
                report = await self._evaluate_recall_tool(
                    step, decision.next_action_plan, recall_request, tool_rounds
                )
            else:
                assert bash_command is not None
                report = await self._evaluate_bash_tool(step, bash_command, tool_rounds)
            self._log_reflection_report(step, report)
            decision = report.decision
        return report

    async def _evaluate_recall_tool(
        self,
        step: int,
        request_text: str,
        recall_request: dict[str, Any],
        tool_rounds: int,
    ) -> ReflectionReport:
        rt = self.rt
        await rt._emit("history.recalling", step=step, request=request_text[:80])
        recalled = rt.history.recall_window(
            recall_request["start"],
            recall_request["end"],
            last_seconds=recall_request["last_seconds"],
            keyword=recall_request["keyword"],
            range_kind=recall_request.get("range_kind"),
            range_start=recall_request.get("range_start"),
            range_end=recall_request.get("range_end"),
        )
        rt.history.log_recall(recalled)
        await rt._emit(
            "history.recalled",
            step=step,
            range=recalled.range_desc
            or f"{recalled.start_ts_str}..{recalled.end_ts_str}",
            keyword=recalled.keyword,
            matched_lines=recalled.total_matched_lines,
            attached_frames=len(recalled.frames),
        )
        return await rt.reflector.evaluate_with_recall(
            goal=self.goal,
            step=step,
            memory=rt.memory,
            recalled=recalled,
            history_path=str(rt.history.history_path),
            recall_index=tool_rounds,
        )

    async def _evaluate_bash_tool(
        self, step: int, bash_command: str, tool_rounds: int
    ) -> ReflectionReport:
        rt = self.rt
        await rt._emit("bash.started", step=step, command=bash_command)
        bash_result = await run_safe_bash(
            bash_command,
            cwd=rt.history.session_dir,
            timeout_s=rt.cfg.agent.slow_bash_timeout_s,
        )
        rt.history.log_bash(
            bash_result.command,
            exit_code=bash_result.exit_code,
            elapsed_ms=bash_result.elapsed_ms,
            stdout=bash_result.stdout,
            stderr=bash_result.stderr,
            blocked=bash_result.blocked,
        )
        await rt._emit(
            "bash.result",
            step=step,
            command=bash_result.command,
            exit_code=bash_result.exit_code,
            blocked=bash_result.blocked,
            timed_out=bash_result.timed_out,
            elapsed_ms=round(bash_result.elapsed_ms, 1),
        )
        return await rt.reflector.evaluate_with_bash(
            goal=self.goal,
            step=step,
            memory=rt.memory,
            bash_result=bash_result,
            tool_index=tool_rounds,
        )

    async def _record_frames_during_think(
        self, stop: asyncio.Event, captured: list[ScreenFrame]
    ) -> None:
        rt = self.rt
        interval_s = max(0.18, rt.cfg.agent.think_frame_interval_ms / 1000.0)
        last_frame = rt._latest_frame
        while not stop.is_set() and not rt._cancel_event.is_set():
            if not rt._live_stream_frames:
                rt._live_stream_event.clear()
                try:
                    await asyncio.wait_for(
                        rt._live_stream_event.wait(), timeout=interval_s
                    )
                except TimeoutError:
                    pass
            if stop.is_set() or rt._cancel_event.is_set():
                break
            candidates: list[ScreenFrame] = []
            if rt._live_stream_frames:
                candidates.extend(rt._live_stream_frames)
                rt._live_stream_frames.clear()
            elif rt._frame_provider is not None:
                try:
                    candidate = await asyncio.to_thread(
                        rt._frame_provider, rt._frame_seq + 1
                    )
                    if candidate is not None:
                        candidates.append(candidate)
                except Exception:
                    pass
            last_frame = await self._archive_changed_thinking_frames(
                candidates,
                last_frame=last_frame,
                captured_frames=captured,
            )

    async def _archive_changed_thinking_frames(
        self,
        candidates: list[ScreenFrame],
        *,
        last_frame: ScreenFrame | None,
        captured_frames: list[ScreenFrame],
    ) -> ScreenFrame | None:
        rt = self.rt
        for candidate in candidates:
            if last_frame is not None and candidate.display_id == last_frame.display_id:
                if candidate.jpeg_bytes == last_frame.jpeg_bytes:
                    continue
                ratio = await asyncio.to_thread(
                    rt._visual_diff_ratio, last_frame.jpeg_bytes, candidate.jpeg_bytes
                )
                if ratio < 0.015:
                    continue
            last_frame = candidate
            previous_seq = rt._frame_seq
            saved = rt._ingest_live_frame(candidate, label="during_think")
            if saved.seq != previous_seq:
                captured_frames.append(saved)
        return last_frame

    async def _deliver_completed_plan(
        self, step: int, plan: str, post_frame: ScreenFrame | None
    ) -> None:
        rt = self.rt
        plan_text = (plan or "").strip()
        if not plan_text:
            return
        say_command = parse_action_line(plan_text.splitlines()[0])
        if (
            say_command is None
            or say_command.verb != "say"
            or not say_command.args.get("text")
        ):
            return
        say_text = str(say_command.args["text"])
        await rt._emit("assistant.reply", step=step, text=say_text)
        await rt._emit(
            "action.emit",
            step=step,
            raw=say_command.raw,
            verb=say_command.verb,
            args=say_command.args,
        )
        result = await rt.executor.execute(
            say_command, post_frame or self.initial_frame
        )
        await rt._emit("action.result", step=step, **result.to_dict())
        rt.history.log_actions(step, say_command.raw, [result])

    async def _finish_result(self) -> dict[str, Any]:
        rt = self.rt
        state = self.state
        if state.final_status != "stopped":
            llm_url = getattr(getattr(rt.llm, "cfg", None), "base_url", "") or ""
            is_public_wan = bool(llm_url) and not llm_url.startswith(
                ("http://127.0.0.1", "http://localhost", "http://[::1]")
            )
            if (
                is_public_wan
                and not getattr(rt.llm, "_dedup_enabled", False)
                and not self.early_partial
                and not self.proactive_watch
                and rt.memory.stats()["attached_images"] > 6
            ):
                rt.memory.prune_old_images(keep_recent_frames=3)
            if rt.memory.should_idle_rollover():
                if rt.memory.rollover_for_prefill():
                    self._log_eviction()
            rt._schedule_background_prefill()

        result: dict[str, Any] = {
            "status": state.final_status,
            "goal": self.goal,
            "total_steps": state.step,
            "history_file": str(rt.history.history_path),
            "steps": state.all_steps,
            "last_reflection": rt._last_reflection.model_dump()
            if rt._last_reflection
            else None,
            "context": rt.memory.stats(),
        }
        if state.final_status == "error" and state.shortcut_failed_in_task:
            result["error"] = "快捷打开应用失败"
        if state.acted_any:
            await rt._emit(
                "task.completed",
                status=state.final_status,
                goal=self.goal,
                total_steps=state.step,
            )
        return result
