# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""7x24 always-on streaming runtime with:
a) No-CoT fast streaming model -> actions execute IMMEDIATELY line-by-line while tokens are still streaming.
b) Post-action low-thinking model -> strict JSON deciding `task_completed`, `should_continue`, and `next_action_plan`.
c) Shared 32K KV-cache memory (immutable system prompt + append-only timestamped screenshots/actions)
   + persistent `history.txt` & `frames/` archive.
"""
from __future__ import annotations

import asyncio
import inspect
import io
import math
import sys
import time
from typing import Any, Awaitable, Callable

from PIL import Image, ImageChops, ImageDraw, ImageStat

from ..actions.desktop_shortcuts import is_frontmost
from ..actions.executor import (
    ActionExecutor,
    DryRunExecutor,
    MacOSExecutor,
    _catmull_rom_smooth,
    capture_macos_screen,
    capture_platform_screen,
    check_macos_permissions,
    check_platform_permissions,
    make_platform_executor,
    normalize_device_target,
)
from ..actions.parser import match_instant_partial_prep
from ..audio.asr import FastASR, make_asr
from ..audio.vad import StreamingVAD, make_vad
from ..config import AppConfig
from ..context.history_store import HistoryStore
from ..context.memory import SharedKVCacheMemory32K
from ..llm import responses_bridge
from ..llm.client import DualModeLLM, UnifiedDualModeLLM
from ..types import (
    ActionCommand,
    ActionResult,
    EngineEvent,
    ReflectionDecision,
    ScreenFrame,
)
from .action_stream import _OVERLAY_VERBS as _OVERLAY_VERBS
from .goal_runner import _FAST_OUTPUT, GoalRunner
from .prompts import system_prompt
from .reflector import PostActionReflector

EventCallback = Callable[[EngineEvent], Awaitable[None] | None]


class SkyDiveRuntime:
    def __init__(
        self,
        cfg: AppConfig | None = None,
        *,
        llm: DualModeLLM | None = None,
        asr: FastASR | None = None,
        executor: ActionExecutor | None = None,
        history: HistoryStore | None = None,
        frame_provider: Callable[[int], ScreenFrame] | None = None,
        fresh_frame_provider: Callable[[int], ScreenFrame | Awaitable[ScreenFrame] | None] | None = None,
        display_provider: Callable[[], int] | None = None,
    ):
        self.cfg = cfg or AppConfig()
        self.fast_output = _FAST_OUTPUT
        self.preview_only = False
        if history is not None:
            self.history: HistoryStore = history
        elif self.cfg.context.persistent_desktop_memory:
            self.history = HistoryStore(
                self.cfg.context.runs_dir,
                session_id=self.cfg.context.desktop_memory_id,
                include_legacy_sessions=True,
            )
        else:
            self.history = HistoryStore(self.cfg.context.runs_dir)
        self._owns_llm = llm is None
        self._owns_asr = asr is None
        self.llm: DualModeLLM = llm or UnifiedDualModeLLM(self.cfg.llm, session_id=self.history.session_id)
        self.asr: FastASR = asr or make_asr(self.cfg.asr)
        self._custom_executor = executor is not None
        self.executor: ActionExecutor = executor or self._build_default_executor()
        self.vad: StreamingVAD = make_vad(self.cfg.vad)
        self.memory = SharedKVCacheMemory32K(system_prompt(self.cfg.agent.allow_slow_bash), self.cfg.context)
        self.reflector = PostActionReflector(self.llm)
        self._frame_provider = frame_provider
        self._fresh_frame_provider = fresh_frame_provider
        self._display_provider = display_provider

        self._latest_frame: ScreenFrame | None = None
        self._initial_frame_recorded: bool = False
        self._frame_seq: int = getattr(self.history, "last_frame_seq", 0)
        if self.cfg.context.restore_recent_memory and hasattr(self.history, "build_startup_digest"):
            digest = self.history.build_startup_digest()
            if digest:
                self.memory.append_user(digest, frame=None, tag="prior_memory_digest")
                self.memory.append_assistant(
                    "Understood — prior persistent computer memory loaded.",
                    tag="prior_memory_ack",
                )
        self._subscribers: set[asyncio.Queue[EngineEvent]] = set()
        self._callbacks: list[EventCallback] = []

        self._active_task: asyncio.Task[dict[str, Any]] | None = None
        self._prefill_task: asyncio.Task[None] | None = None
        self._server_len_checked: bool = False
        self._current_goal: str | None = None
        self._state: str = "idle"
        self._cancel_event = asyncio.Event()
        self._resume_event = asyncio.Event()
        self._resume_event.set()  # set = running; cleared = soft-paused while user is speaking
        self._last_reflection: ReflectionDecision | None = None
        self._started_at = time.time()
        self._tasks_processed = 0
        self._user_request_count = 0
        self._active_watch_items: list[str] = []
        self.last_action_finished_at: float = 0.0
        self._pending_partial_text: str | None = None
        self._partial_requeue_task: asyncio.Task[Any] | None = None
        self._early_instant_history: set[str] = set()
        self._early_open: tuple[str, float, asyncio.Future[ActionResult | None]] | None = None
        self._last_visual_seq_seen: int = -1
        self._live_stream_notes: list[str] = []
        self._live_stream_frames: list[ScreenFrame] = []
        self._live_stream_event = asyncio.Event()
        self._live_speech_event = asyncio.Event()

    @property
    def session_id(self) -> str:
        return self.history.session_id

    @property
    def is_idle(self) -> bool:
        return self._state == "idle" and (self._active_task is None or self._active_task.done())

    @staticmethod
    def _annotate_pointer_marker(
        frame: ScreenFrame | None,
        step_results: list[ActionResult],
        *,
        coord_space: str = "pixel",
    ) -> tuple[ScreenFrame | None, tuple[int, int] | None]:
        """Draw a crisp red crosshair at the last pointer target and mirror desktop overlay ink strokes
        so closed-loop verification sees `OverlayPanel` drawings excluded from ScreenCaptureKit."""
        if frame is None:
            return None, None
        pt: tuple[int, int] | None = None
        for r in reversed(step_results):
            v = r.command.verb.lower()
            a = r.command.args
            if v in ("click", "double_click", "right_click", "move", "scroll") and "x" in a and "y" in a:
                pt = (int(a["x"]), int(a["y"]))
                break
            if v == "drag" and "x2" in a and "y2" in a:
                pt = (int(a["x2"]), int(a["y2"]))
                break
        ink_cmds = [r.command for r in step_results if r.ok and r.command.verb.lower() in ("circle", "ellipse", "stroke")]
        if pt is None and not ink_cmds:
            return frame, None
        try:
            with Image.open(io.BytesIO(frame.jpeg_bytes)) as raw_im:
                im = raw_im.convert("RGB")
                w, h = im.size
                draw = ImageDraw.Draw(im)

                def _map_xy(x: float, y: float) -> tuple[float, float]:
                    if coord_space == "pixel":
                        return (max(0.0, min(float(w - 1), float(x))), max(0.0, min(float(h - 1), float(y))))
                    return (
                        max(0.0, min(1000.0, float(x))) / 1000.0 * max(1, w - 1),
                        max(0.0, min(1000.0, float(y))) / 1000.0 * max(1, h - 1),
                    )

                for cmd in ink_cmds:
                    cv = cmd.verb.lower()
                    ca = cmd.args
                    if cv == "circle":
                        cx_f, cy_f = _map_xy(float(ca["cx"]), float(ca["cy"]))
                        rx_f, _ = _map_xy(float(ca["cx"]) + float(ca["r"]), float(ca["cy"]))
                        rad_f = max(2.0, abs(rx_f - cx_f))
                        segs = max(16, min(72, int(ca.get("segments", 36))))
                        pts = [(cx_f + rad_f * math.cos(2.0 * math.pi * i / segs), cy_f + rad_f * math.sin(2.0 * math.pi * i / segs)) for i in range(segs + 1)]
                        draw.line(pts, fill=(252, 199, 46), width=5)
                    elif cv == "ellipse":
                        cx_f, cy_f = _map_xy(float(ca["cx"]), float(ca["cy"]))
                        rx_f, _ = _map_xy(float(ca["cx"]) + float(ca["rx"]), float(ca["cy"]))
                        _, ry_f = _map_xy(float(ca["cx"]), float(ca["cy"]) + float(ca["ry"]))
                        rx_v, ry_v = max(2.0, abs(rx_f - cx_f)), max(2.0, abs(ry_f - cy_f))
                        ang = math.radians(float(ca.get("angle", 0.0)))
                        cs, sn = math.cos(ang), math.sin(ang)
                        segs = max(16, min(72, int(ca.get("segments", 36))))
                        pts = []
                        for i in range(segs + 1):
                            th = 2.0 * math.pi * i / segs
                            lx, ly = rx_v * math.cos(th), ry_v * math.sin(th)
                            pts.append((cx_f + lx * cs - ly * sn, cy_f + lx * sn + ly * cs))
                        col = (46, 209, 122) if (cy_f > h * 0.56 and max(rx_v, ry_v) < min(w, h) * 0.11) else (245, 76, 138)
                        draw.line(pts, fill=col, width=5)
                    elif cv == "stroke":
                        raw_pts = [_map_xy(float(p[0]), float(p[1])) for p in (ca.get("points") or []) if len(p) >= 2]
                        smooth = _catmull_rom_smooth(raw_pts)
                        if len(smooth) >= 2:
                            dx = abs(raw_pts[-1][0] - raw_pts[0][0])
                            dy = raw_pts[-1][1] - raw_pts[0][1]
                            col = (46, 209, 122) if dy > max(40.0, dx * 1.1) else (56, 189, 248)
                            draw.line(smooth, fill=col, width=5)

                if pt is not None:
                    cx_i, cy_i = int(round(_map_xy(pt[0], pt[1])[0])), int(round(_map_xy(pt[0], pt[1])[1]))
                    rad = 14
                    draw.ellipse((cx_i - rad - 1, cy_i - rad - 1, cx_i + rad + 1, cy_i + rad + 1), outline=(255, 255, 255), width=2)
                    draw.ellipse((cx_i - rad, cy_i - rad, cx_i + rad, cy_i + rad), outline=(255, 32, 32), width=3)
                    draw.line((cx_i - rad - 7, cy_i, cx_i + rad + 7, cy_i), fill=(255, 32, 32), width=2)
                    draw.line((cx_i, cy_i - rad - 7, cx_i, cy_i + rad + 7), fill=(255, 32, 32), width=2)
                    draw.ellipse((cx_i - 3, cy_i - 3, cx_i + 3, cy_i + 3), fill=(255, 32, 32))
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=65)
                return ScreenFrame(
                    jpeg_bytes=buf.getvalue(),
                    width=w,
                    height=h,
                    seq=frame.seq,
                    ts=frame.ts,
                    mime_type="image/jpeg",
                ), pt
        except Exception:
            return frame, pt

    @staticmethod
    def _downscale_frame(frame: ScreenFrame, max_edge: int, jpeg_quality: int = 65) -> ScreenFrame:
        if max_edge <= 0 or max(frame.width, frame.height) <= max_edge:
            return frame
        try:
            with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
                im = im.convert("RGB")
                w, h = im.size
                if max(w, h) <= max_edge:
                    return frame
                scale = max_edge / float(max(w, h))
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=jpeg_quality)
                return ScreenFrame(
                    jpeg_bytes=buf.getvalue(),
                    width=im.width,
                    height=im.height,
                    seq=frame.seq,
                    ts=frame.ts,
                    mime_type="image/jpeg",
                )
        except Exception:
            return frame

    # ----------------------------------------------------------------- events
    def subscribe(self) -> asyncio.Queue[EngineEvent]:
        q: asyncio.Queue[EngineEvent] = asyncio.Queue(maxsize=256)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[EngineEvent]) -> None:
        self._subscribers.discard(q)

    def on_event(self, cb: EventCallback) -> None:
        self._callbacks.append(cb)

    async def _emit(self, kind: str, **data: Any) -> None:
        ev = EngineEvent(kind, data)  # type: ignore[arg-type]
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(ev)
        for cb in list(self._callbacks):
            r = cb(ev)
            if asyncio.iscoroutine(r):
                await r

    # ------------------------------------------------------------------ state
    def status(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "uptime_s": round(time.time() - self._started_at, 1),
            "session_id": self.history.session_id,
            "history_file": str(self.history.history_path),
            "current_goal": self._current_goal,
            "tasks_processed": self._tasks_processed,
            "has_frame": self._latest_frame is not None,
            "frame_seq": self._frame_seq,
            "dialect": self.cfg.llm.dialect,
            "model": self.cfg.llm.model,
            "llm_base_url": self.cfg.llm.base_url,
            "vad_backend": self.vad.backend_name,
            "asr_mode": self.cfg.asr.mode,
            "asr_endpoint": self.cfg.asr.endpoint,
            "asr_model": self.cfg.asr.model,
            "dry_run": self.cfg.agent.dry_run,
            "auto_capture_screen": self.cfg.agent.auto_capture_screen,
            "device_target": normalize_device_target(self.cfg.agent.device_target),
            "executor": type(self.executor).__name__,
            "permissions": self._check_permissions(),
            "context": self.memory.stats(),
            "last_reflection": self._last_reflection.model_dump() if self._last_reflection else None,
        }

    def _resolved_target(self) -> str:
        return normalize_device_target(self.cfg.agent.device_target)

    def _build_default_executor(self) -> ActionExecutor:
        if self.cfg.agent.dry_run:
            return DryRunExecutor()
        target = self._resolved_target()
        if target == "macos":
            return MacOSExecutor(coord_space=self.cfg.agent.coord_space)
        return make_platform_executor(
            target=target,
            dry_run=False,
            coord_space=self.cfg.agent.coord_space,
            adb_serial=self.cfg.agent.adb_serial,
            adb_path=self.cfg.agent.adb_path,
        )

    def _check_permissions(self) -> dict[str, Any]:
        target = self._resolved_target()
        if target == "macos":
            return check_macos_permissions()
        return check_platform_permissions(
            target=target,
            adb_serial=self.cfg.agent.adb_serial,
            adb_path=self.cfg.agent.adb_path,
        )

    def _capture_native_screen(self, *, max_edge: int, jpeg_quality: int, seq: int) -> ScreenFrame:
        target = self._resolved_target()
        if target == "macos":
            return capture_macos_screen(max_edge=max_edge, jpeg_quality=jpeg_quality, seq=seq)
        return capture_platform_screen(
            target=target,
            max_edge=max_edge,
            jpeg_quality=jpeg_quality,
            seq=seq,
            adb_serial=self.cfg.agent.adb_serial,
            adb_path=self.cfg.agent.adb_path,
        )

    @property
    def latest_frame(self) -> ScreenFrame | None:
        return self._latest_frame

    def set_mode(self, *, dry_run: bool | None = None, auto_capture_screen: bool | None = None) -> dict[str, Any]:
        if dry_run is not None:
            self.cfg.agent.dry_run = bool(dry_run)
            if not self._custom_executor:
                self.executor = self._build_default_executor()
        if auto_capture_screen is not None:
            self.cfg.agent.auto_capture_screen = bool(auto_capture_screen)
        return {
            "dry_run": self.cfg.agent.dry_run,
            "auto_capture_screen": self.cfg.agent.auto_capture_screen,
            "executor": type(self.executor).__name__,
        }

    def capture_now(self, label: str = "manual_capture") -> ScreenFrame:
        if self._frame_provider is not None:
            self._frame_seq += 1
            f = self._frame_provider(self._frame_seq)
        else:
            self._frame_seq += 1
            f = self._capture_native_screen(
                max_edge=self.cfg.agent.watch_max_edge,
                jpeg_quality=self.cfg.agent.jpeg_quality,
                seq=self._frame_seq,
            )
        saved = self.history.save_frame(f, label=label)
        self._latest_frame = saved
        self._notify_frame_sync(saved, label)
        return saved

    def _notify_frame_sync(self, frame: ScreenFrame, label: str) -> None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(
                self._emit(
                    "frame.captured",
                    seq=frame.seq,
                    width=frame.width,
                    height=frame.height,
                    label=label,
                    saved_path=frame.saved_path,
                )
            )
        except RuntimeError:
            pass

    def update_frame(
        self,
        jpeg_bytes: bytes,
        width: int,
        height: int,
        *,
        mime_type: str = "image/jpeg",
        label: str = "screen",
    ) -> ScreenFrame:
        self._frame_seq += 1
        raw_frame = ScreenFrame(
            jpeg_bytes=jpeg_bytes,
            width=width,
            height=height,
            seq=self._frame_seq,
            mime_type=mime_type,
        )
        saved = self.history.save_frame(raw_frame, label=label)
        self._latest_frame = saved
        self._notify_frame_sync(saved, label)
        return saved

    def _capture_if_enabled(self, label: str) -> ScreenFrame | None:
        if self._frame_provider is not None:
            self._frame_seq += 1
            f = self._frame_provider(self._frame_seq)
            saved = self.history.save_frame(f, label=label)
            self._latest_frame = saved
            self._notify_frame_sync(saved, label)
            return saved
        if self.cfg.agent.auto_capture_screen:
            try:
                self._frame_seq += 1
                f = self._capture_native_screen(
                    max_edge=self.cfg.agent.watch_max_edge,
                    jpeg_quality=self.cfg.agent.jpeg_quality,
                    seq=self._frame_seq,
                )
                saved = self.history.save_frame(f, label=label)
                self._latest_frame = saved
                self._notify_frame_sync(saved, label)
                return saved
            except Exception:
                return self._latest_frame
        return self._latest_frame

    def _store_captured_frame(self, frame: ScreenFrame, label: str) -> ScreenFrame:
        """Sequence, archive, and publish a frame obtained from a pull/fresh capture source."""
        self._frame_seq += 1
        sequenced = ScreenFrame(
            jpeg_bytes=frame.jpeg_bytes,
            width=frame.width,
            height=frame.height,
            seq=self._frame_seq,
            ts=frame.ts,
            mime_type=frame.mime_type,
        )
        saved = self.history.save_frame(sequenced, label=label)
        self._latest_frame = saved
        self._notify_frame_sync(saved, label)
        return saved

    async def _capture_post_action_frame(
        self,
        label: str,
        *,
        fresh_after: float,
        overlap_timeout: bool = False,
    ) -> tuple[ScreenFrame | None, bool]:
        """Obtain a post-action confirmation frame that is guaranteed to postdate `fresh_after`.

        The streaming ScreenCaptureKit path can lag behind an action by up to ~2s (emission throttle,
        change-gated emit, heartbeat), and cached "latest frame" providers keep returning pre-action
        bytes/seq. Pulling a fresh frame (on-demand app capture, or waiting for a frame with a newer
        timestamp) prevents the model from verifying a toggle action against an old screenshot.
        Returns `(frame, is_fresh)` where `is_fresh=False` marks a timeout fallback.
        """
        start = time.monotonic()
        if self._fresh_frame_provider is not None:
            try:
                cand = self._fresh_frame_provider(self._frame_seq + 1)
                if inspect.isawaitable(cand):
                    cand = await cand
                if cand is not None and cand.ts > fresh_after:
                    return self._store_captured_frame(cand, label), True
            except Exception as exc:
                print(f"[SCREEN] Fresh post-action capture failed ({label}): {exc}", flush=True)

        if self._frame_provider is not None:
            timeout_s = max(0.0, self.cfg.agent.post_action_fresh_timeout_ms / 1000.0)
            deadline = (start if overlap_timeout else time.monotonic()) + timeout_s
            last: ScreenFrame | None = None
            while True:
                try:
                    cand = await asyncio.to_thread(self._frame_provider, self._frame_seq + 1)
                except Exception:
                    cand = None
                if cand is not None:
                    last = cand
                    if cand.ts > fresh_after:
                        # A cache timestamp can be the time the App packet arrived.
                        # It cannot replace a failed explicit request for repeat checks.
                        trusted = not (overlap_timeout and self._fresh_frame_provider is not None)
                        return self._store_captured_frame(cand, label), trusted
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(0.04, remaining))
            if last is not None:
                return self._store_captured_frame(last, label), False

        if self.cfg.agent.auto_capture_screen:
            try:
                self._frame_seq += 1
                f = await asyncio.to_thread(
                    self._capture_native_screen,
                    max_edge=self.cfg.agent.watch_max_edge,
                    jpeg_quality=self.cfg.agent.jpeg_quality,
                    seq=self._frame_seq,
                )
                saved = self.history.save_frame(f, label=label)
                self._latest_frame = saved
                self._notify_frame_sync(saved, label)
                return saved, True
            except Exception:
                return self._latest_frame, False
        return self._latest_frame, not overlap_timeout

    # ----------------------------------------------------------------- intake
    async def feed_audio_pcm(self, pcm16: bytes, sample_rate: int | None = None) -> list[dict[str, Any]]:
        rate = sample_rate or self.cfg.vad.sample_rate
        triggered: list[dict[str, Any]] = []
        for ev in self.vad.feed(pcm16):
            if ev.kind == "speech_start":
                await self._emit("vad.speech_start", duration_ms=round(ev.duration_ms, 1), prob=ev.speech_prob)
            elif ev.kind == "speech_end":
                await self._emit("vad.speech_end", duration_ms=round(ev.duration_ms, 1))
                try:
                    asr_ev = await self.asr.transcribe(ev.pcm, rate)
                except Exception as exc:
                    await self._emit("error", stage="asr", message=f"ASR failed ({self.cfg.asr.endpoint}): {exc}")
                    continue
                await self._emit("asr.final", text=asr_ev.text, elapsed_ms=round(asr_ev.elapsed_ms, 1))
                if asr_ev.text.strip():
                    info = await self.submit_text(asr_ev.text, source="voice", wait=False)
                    triggered.append({"text": asr_ev.text, **info})
        return triggered

    async def flush_audio(self, sample_rate: int | None = None) -> list[dict[str, Any]]:
        rate = sample_rate or self.cfg.vad.sample_rate
        triggered: list[dict[str, Any]] = []
        for ev in self.vad.flush():
            if ev.kind == "speech_end":
                await self._emit("vad.speech_end", duration_ms=round(ev.duration_ms, 1))
                try:
                    asr_ev = await self.asr.transcribe(ev.pcm, rate)
                except Exception as exc:
                    await self._emit("error", stage="asr", message=f"ASR failed ({self.cfg.asr.endpoint}): {exc}")
                    continue
                await self._emit("asr.final", text=asr_ev.text, elapsed_ms=round(asr_ev.elapsed_ms, 1))
                if asr_ev.text.strip():
                    info = await self.submit_text(asr_ev.text, source="voice", wait=False)
                    triggered.append({"text": asr_ev.text, **info})
        return triggered

    def set_soft_pause(self, paused: bool) -> None:
        """Pause/resume action dispatch immediately when user starts speaking (barge-in) without losing KV cache."""
        if paused:
            self._resume_event.clear()
        else:
            self._resume_event.set()

    def _drop_queued_partial(self) -> None:
        """Forget a queued partial and cancel its re-submission if that has not started a run yet."""
        self._pending_partial_text = None
        task = self._partial_requeue_task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()

    async def stop_current(self, reason: str = "user_stop") -> None:
        self._cancel_event.set()
        self._resume_event.set()  # unblock any paused worker so cancellation finishes immediately
        self._drop_queued_partial()
        task = self._active_task
        if task is not None and not task.done():
            self._state = "stopping"
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._active_task = None
        self._current_goal = None
        if reason in ("user_esc", "user_stop") or reason.startswith("nack:"):
            self._active_watch_items.clear()
        self._state = "idle"
        self._cancel_event.clear()
        self.last_action_finished_at = time.monotonic()
        if reason in ("user_esc", "user_stop") or reason.startswith("nack:"):
            self.memory.append_user(
                f"[USER STOPPED TASK ({reason})] The user explicitly cancelled the previous task. Do NOT resume, retry, or repeat it.",
                frame=None,
                tag="user_cancelled_notice",
            )
            self.memory.append_assistant("Understood — stopped and will not resume the cancelled task.", tag="user_cancelled_ack")
        await self._emit("task.stopped", reason=reason)

    def _desktop_shortcut_enabled(self) -> bool:
        return (
            sys.platform == "darwin" and self._resolved_target() == "macos"
            and responses_bridge.uses_bridge(self.cfg.llm)
            and self.cfg.llm.model in responses_bridge.MODELS
        )

    @staticmethod
    def _same_shortcut_command(left: ActionCommand, right: ActionCommand) -> bool:
        return (
            left.verb.lower() == right.verb.lower() == "open_app"
            and str(left.args.get("text", "")).strip().casefold()
            == str(right.args.get("text", "")).strip().casefold()
        )

    def _verified_shortcut(self, shortcut: ActionCommand, results: list[ActionResult]) -> bool:
        """A whole, single-app request can finish on a local OS receipt only."""
        return (
            self.cfg.llm.bridge_effort == "low"
            and not self.cfg.agent.dry_run
            and len(results) == 1
            and results[0].ok
            and not results[0].simulated
            and is_frontmost(shortcut.args["text"])
        )

    def reset_partial_actions(self) -> None:
        self._early_instant_history.clear()
        self._early_open = None

    def _is_low_effort_pure_say(self, results: list[ActionResult]) -> bool:
        if not responses_bridge.uses_bridge(self.cfg.llm) or self.cfg.llm.bridge_effort != "low":
            return False
        if not results or any(not r.ok for r in results):
            return False
        verbs = [r.command.verb.lower() for r in results]
        if any(verb not in {"say", "done"} for verb in verbs):
            return False
        if "done" not in verbs:
            return False
        return any(
            verb == "say" and str(result.command.args.get("text", "")).strip()
            for verb, result in zip(verbs, results)
        )

    async def submit_text(
        self,
        text: str,
        *,
        source: str = "text",
        wait: bool = True,
    ) -> dict[str, Any]:
        goal = text.strip()
        if not goal:
            raise ValueError("empty input text")

        if self._prefill_task is not None and not self._prefill_task.done():
            self._prefill_task.cancel()
            await asyncio.gather(self._prefill_task, return_exceptions=True)
            self._prefill_task = None
        if self._active_task is not None and not self._active_task.done():
            await self.stop_current(reason="superseded_by_new_input")

        self._cancel_event.clear()
        self._resume_event.set()
        self._drop_queued_partial()
        prior = self._early_open if source == "voice" and not self.cfg.agent.dry_run else None
        self.reset_partial_actions()
        self._last_reflection = None
        self._live_stream_notes.clear()
        self._live_stream_frames.clear()
        self._live_stream_event.clear()
        self._live_speech_event.clear()
        self._current_goal = goal
        self._state = "running"
        self.history.log_user_input(goal, source=source)
        await self._emit("input.accepted", source=source, text=goal)
        self._active_task = asyncio.create_task(
            self._run_goal(goal, source=source, prior_open=prior)
        )
        if wait:
            return await self._active_task
        return {"status": "started", "goal": goal, "source": source}

    async def submit_partial_speech(
        self,
        partial_text: str,
        *,
        wait: bool = False,
        allow_instant_match: bool = True,
    ) -> dict[str, Any]:
        """Speculatively run 1 safe preparatory action while the user is still speaking.

        1) Zero-LLM instant fast-path for unambiguous overlay clears and app/site opens.
        2) Otherwise runs a fast LLM speculative step (reusing fresh cached frame to avoid re-upload).
        3) If an earlier LLM partial is still running, queues the newest partial instead of dropping it.
        """
        text = partial_text.strip()
        if not self.cfg.agent.early_action_on_partial or not text:
            return {"status": "skipped", "reason": "disabled_or_empty"}

        # 1. Immediate overlay clear or app/site open.
        instant_cmd = match_instant_partial_prep(text) if allow_instant_match else None
        if instant_cmd is not None:
            sig = instant_cmd.raw.lower()
            if sig in self._early_instant_history:
                reason = "already_cleared" if instant_cmd.verb == "clear" else "already_opened"
                return {"status": "early_noop", "partial": text, "reason": reason}
            self._early_instant_history.add(sig)
            receipt = None
            if instant_cmd.verb == "open_app" and self._desktop_shortcut_enabled():
                receipt = asyncio.get_running_loop().create_future()
                self._early_open = (sig, time.monotonic(), receipt)
            self._pending_partial_text = None
            if self._active_task is not None and not self._active_task.done() and self._state == "early_acting":
                await self.stop_current(reason="superseded_by_instant_partial")
            self.history.log_user_input(text, source="voice_partial")
            await self._emit("action.emit", step=1, raw=instant_cmd.raw, verb=instant_cmd.verb, args=instant_cmd.args)
            try:
                res = await self.executor.execute(instant_cmd, self._latest_frame)
            except BaseException:
                if receipt is not None:
                    receipt.set_result(None)
                raise
            if receipt is not None:
                receipt.set_result(res if res.ok and not res.simulated else None)
            await self._emit("action.result", step=1, **res.to_dict())
            self.history.log_actions(1, instant_cmd.raw, [res])
            evicted = self.memory.append_user(
                f"[MODE: FAST_ACTION]\nTrigger: partial_speech (instant action)\n"
                f"Partial user speech: {text}",
                frame=None,
                tag="fast_partial_instant",
            )
            if evicted:
                st = self.memory.stats()
                self.history.log_eviction(st["evicted_turns"], st["kept_turns"], st["estimated_tokens"])
            self.memory.append_assistant(instant_cmd.raw, tag="fast_partial_instant_reply")
            self.last_action_finished_at = time.monotonic()
            print(f"[EARLY INSTANT] {res.elapsed_ms:.1f}ms -> {instant_cmd.verb}", flush=True)
            return {"status": "early_acted", "partial": text, "instant": True, "actions": [res.to_dict()]}

        # 2. If an earlier LLM partial is still in-flight, queue the newest partial so it fires right after
        if self._state == "early_acting" and self._active_task is not None and not self._active_task.done():
            self._pending_partial_text = text
            return {"status": "queued", "partial": text}

        if self._prefill_task is not None and not self._prefill_task.done():
            self._prefill_task.cancel()
            await asyncio.gather(self._prefill_task, return_exceptions=True)
            self._prefill_task = None
        if self._active_task is not None and not self._active_task.done():
            await self.stop_current(reason="superseded_by_partial_speech")

        self._cancel_event.clear()
        self._resume_event.set()
        self._pending_partial_text = None
        self._current_goal = f"[partial] {text}"
        self._state = "early_acting"
        self.history.log_user_input(text, source="voice_partial")
        self._active_task = asyncio.create_task(
            self._run_goal(text, source="voice_partial", early_partial=True)
        )
        if wait:
            return await self._active_task
        return {"status": "early_started", "partial": text}

    def _ingest_live_frame(self, frame: ScreenFrame, *, label: str) -> ScreenFrame:
        """Downscale, deduplicate, sequence, and archive a live stream frame consistently."""
        compact = self._downscale_frame(frame, self.cfg.agent.watch_max_edge)
        if self._latest_frame is not None and compact.jpeg_bytes == self._latest_frame.jpeg_bytes:
            return self._latest_frame
        self._frame_seq += 1
        sequenced = ScreenFrame(
            jpeg_bytes=compact.jpeg_bytes,
            width=compact.width,
            height=compact.height,
            seq=self._frame_seq,
            ts=compact.ts,
            mime_type=compact.mime_type,
        )
        saved = self.history.save_frame(sequenced, label=label)
        self._latest_frame = saved
        return saved

    def _drain_live_frames(self, *, label: str, min_ts: float | None = None) -> list[ScreenFrame]:
        """Archive and return all distinct queued live frames in chronological order."""
        if not self._live_stream_frames:
            return []
        raw_list = list(self._live_stream_frames)
        self._live_stream_frames.clear()
        if min_ts is not None:
            raw_list = [raw for raw in raw_list if raw.ts >= min_ts]
        archived: list[ScreenFrame] = []
        for raw in raw_list:
            prev_seq = self._frame_seq
            saved = self._ingest_live_frame(raw, label=label)
            if saved.seq != prev_seq or not archived:
                if not archived or saved.seq != archived[-1].seq:
                    archived.append(saved)
        return archived

    @classmethod
    def _sample_motion_frames(
        cls,
        frames: list[ScreenFrame],
        max_frames: int = 5,
    ) -> tuple[ScreenFrame | None, list[ScreenFrame]]:
        """Select up to `max_frames` chronological frames (`primary`, `extras`) for temporal motion grounding.

        Intermediate trajectory frames are compacted to 768px max-edge to minimize token overhead while
        keeping the final live frame at full resolution for exact pixel coordinate grounding.
        """
        if not frames:
            return None, []
        if len(frames) == 1 or max_frames <= 1:
            return frames[-1], []
        if len(frames) <= max_frames:
            picked = list(frames)
        else:
            indices = [round(i * (len(frames) - 1) / (max_frames - 1)) for i in range(max_frames)]
            seen: set[int] = set()
            picked = []
            for idx in indices:
                if idx not in seen:
                    seen.add(idx)
                    picked.append(frames[idx])
        # Compact intermediate trajectory frames to 640px max-edge (~4x fewer tokens & bytes)
        # while keeping the final live frame at full resolution for exact pixel coordinate grounding.
        compacted: list[ScreenFrame] = []
        for fr in picked[:-1]:
            c = cls._downscale_frame(fr, 640, jpeg_quality=50)
            compacted.append(
                ScreenFrame(
                    jpeg_bytes=c.jpeg_bytes,
                    width=c.width,
                    height=c.height,
                    seq=fr.seq,
                    ts=fr.ts,
                    mime_type=c.mime_type,
                    saved_path=fr.saved_path,
                )
            )
        compacted.append(picked[-1])
        return compacted[0], compacted[1:]

    def push_live_stream_update(
        self,
        *,
        speech: str | None = None,
        frame: ScreenFrame | None = None,
        change_ratio: float = 0.0,
    ) -> None:
        """Feed live incremental speech or visual screen changes directly into an active inference loop."""
        updated = False
        if speech and speech.strip():
            self._live_stream_notes.append(f"Live partial speech: {speech.strip()}")
            self._live_speech_event.set()
            updated = True
        if frame is not None:
            if not self._live_stream_frames or frame.jpeg_bytes != self._live_stream_frames[-1].jpeg_bytes:
                self._live_stream_frames.append(frame)
                if len(self._live_stream_frames) > 24:
                    self._live_stream_frames = self._live_stream_frames[-24:]
            if change_ratio > 0:
                self._live_stream_notes.append(f"Live screen changed ({change_ratio * 100:.1f}%, seq={frame.seq})")
            updated = True
        if len(self._live_stream_notes) > 8:
            self._live_stream_notes = self._live_stream_notes[-8:]
        if updated:
            self._live_stream_event.set()

    async def submit_screen_watch(
        self,
        frame: ScreenFrame,
        *,
        change_ratio: float = 0.0,
        wait: bool = False,
    ) -> dict[str, Any]:
        """Proactively inspect a significant screen change ONLY when idle and user is silent."""
        if not self.is_idle or self.vad.in_speech:
            return {"status": "skipped", "reason": "busy_or_speaking"}

        if self._prefill_task is not None and not self._prefill_task.done():
            self._prefill_task.cancel()
            await asyncio.gather(self._prefill_task, return_exceptions=True)
            self._prefill_task = None

        self._cancel_event.clear()
        self._resume_event.set()
        self._current_goal = "[proactive screen watch]"
        self._state = "watching"
        self._active_task = asyncio.create_task(
            self._run_goal(
                "Observe screen change and assist proactively only if needed",
                source="screen_watch",
                proactive_watch=True,
                watch_frame=frame,
                change_ratio=change_ratio,
            )
        )
        if wait:
            return await self._active_task
        return {"status": "watching", "change_ratio": round(change_ratio, 4)}

    def _schedule_background_prefill(self) -> None:
        """After model output finishes & window rolled over, warm-prefill the new compacted prefix in background."""
        if not self.cfg.context.prefill_on_rollover or not self.memory.needs_prefill:
            return
        if not hasattr(self.llm, "prefill_cache"):
            return
        if self._prefill_task is not None and not self._prefill_task.done():
            return

        async def _run_prefill() -> None:
            try:
                msgs = self.memory.messages()
                elapsed_ms = await self.llm.prefill_cache(msgs)  # type: ignore[attr-defined]
                self.memory.mark_prefilled(elapsed_ms)
                st = self.memory.stats()
                print(
                    f"[PREFILL] Warmed rolled-over prefix ({st['estimated_tokens']} est tokens, "
                    f"epoch={st['prefix_epoch']}) in {elapsed_ms:.1f}ms",
                    flush=True,
                )
                await self._emit("context.prefilled", elapsed_ms=round(elapsed_ms, 1), **st)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[PREFILL WARN] {exc}", flush=True)

        self._prefill_task = asyncio.create_task(_run_prefill())

    @staticmethod
    def _visual_diff_ratio(prev_jpg: bytes | None, curr_jpg: bytes) -> float:
        """True changed-tile fraction (0.0..1.0) masking macOS menu bar & bottom Floating Bar."""
        if prev_jpg is None:
            return 1.0
        if prev_jpg == curr_jpg:
            return 0.0
        try:
            import numpy as np
            with Image.open(io.BytesIO(prev_jpg)) as im_a, Image.open(io.BytesIO(curr_jpg)) as im_b:
                a = np.asarray(im_a.convert("L").resize((64, 36), Image.Resampling.BILINEAR), dtype=np.int16)
                b = np.asarray(im_b.convert("L").resize((64, 36), Image.Resampling.BILINEAR), dtype=np.int16)
            diff = np.abs(a - b)
            diff[0, :] = 0  # mask menu-bar clock / network meter
            diff[int(36 * 0.76):, int(64 * 0.22):int(64 * 0.78)] = 0  # mask floating bar
            return float(np.count_nonzero(diff >= 15)) / float(35 * 64)
        except Exception:
            return 1.0

    def _fast_gpt(self) -> bool:
        cfg = self.cfg
        return (
            cfg.agent.gpt_fast_loop and not cfg.agent.dry_run
            and self._resolved_target() == "macos"
            and responses_bridge.uses_bridge(cfg.llm)
            and cfg.llm.model == responses_bridge.GPT
            and cfg.llm.bridge_effort == "low"
        )

    @staticmethod
    def _changed_around_fixed_control(before: ScreenFrame, after: ScreenFrame, x: int, y: int) -> bool:
        """A modest scene change away from a stationary control is evidence for another
        visual decision, never evidence that the requested task has succeeded."""
        if ((before.width, before.height) != (after.width, after.height)
                or after.ts <= before.ts or before.jpeg_bytes == after.jpeg_bytes):
            return False
        if not (12 <= x < before.width - 12 and 12 <= y < before.height - 12):
            return False
        try:
            with Image.open(io.BytesIO(before.jpeg_bytes)) as a, Image.open(io.BytesIO(after.jpeg_bytes)) as b:
                if a.size != b.size or a.size != (before.width, before.height):
                    return False
                box = (x - 12, y - 12, x + 12, y + 12)
                delta = ImageChops.difference(a.crop(box).convert("RGB"), b.crop(box).convert("RGB"))
                if max(ImageStat.Stat(delta).mean) > 4:
                    return False
            ratio = SkyDiveRuntime._visual_diff_ratio(before.jpeg_bytes, after.jpeg_bytes)
            return 0.02 <= ratio <= 0.25
        except (OSError, ValueError, Image.DecompressionBombError):
            return False

    # ------------------------------------------------------------ core loop
    async def _run_goal(
        self,
        goal: str,
        *,
        source: str,
        proactive_watch: bool = False,
        watch_frame: ScreenFrame | None = None,
        change_ratio: float = 0.0,
        early_partial: bool = False,
        prior_open: tuple[str, float, asyncio.Future[ActionResult | None]] | None = None,
    ) -> dict[str, Any]:
        return await GoalRunner(
            self,
            goal,
            source=source,
            proactive_watch=proactive_watch,
            watch_frame=watch_frame,
            change_ratio=change_ratio,
            early_partial=early_partial,
            prior_open=prior_open,
        ).run()

    async def aclose(self) -> None:
        if self._prefill_task is not None and not self._prefill_task.done():
            self._prefill_task.cancel()
            await asyncio.gather(self._prefill_task, return_exceptions=True)
            self._prefill_task = None
        await self.stop_current(reason="shutdown")
        if self._owns_llm:
            if hasattr(self.llm, "aclose"):
                await self.llm.aclose()
        elif hasattr(self.llm, "release_remote_session"):
            await self.llm.release_remote_session()  # type: ignore[attr-defined]
        if self._owns_asr and hasattr(self.asr, "aclose"):
            await self.asr.aclose()  # type: ignore[attr-defined]
