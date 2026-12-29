# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Full-Duplex Realtime WebSocket Bridge for OpenAI Realtime API & Google Gemini Live API.

Runs completely side-by-side with the default `SkyDiveRuntime` HTTP Dual-Mode VLM engine
(zero modification to `runtime.py`, `memory.py`, or `reflector.py`):
  - `openai_realtime`: OpenAI `/v1/realtime` WebSocket (`input_audio_buffer.append` 24kHz PCM16,
    `conversation.item.create` live screen frames & text, `response.text.delta` / `audio_transcript.delta`)
  - `gemini_live`: Google `BidiGenerateContent` WebSocket (`realtimeInput` 16kHz PCM16 + live JPEG video frames,
    `clientContent` multi-step GUI continuation, `contextWindowCompression` + `sessionResumption` for 7x24 uptime)
  - Normalizes model coordinates on a `0..1000` grid (`X` horizontal, `Y` vertical) so server-side image
    resizing inside cloud Realtime APIs never causes pixel drift, then maps directly to the session's
    configured `coord_space` and dispatches line-by-line through `_SkydiveWireExecutor`!
"""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import inspect
import json
import os
import time
import urllib.request
from typing import Any, Awaitable, Callable
from urllib.parse import ParseResult, parse_qsl, urlencode, urlparse

from ..actions.parser import match_instant_clear, parse_action_line
from ..config import LLMConfig, sanitize_ascii_field
from ..types import ActionCommand, ActionResult, ScreenFrame


def resolve_realtime_provider(cfg: LLMConfig) -> str | None:
    """Return `'openai_realtime'`, `'gemini_live'`, or `None` (standard HTTP VLM mode)."""
    dialect = (cfg.dialect or "").strip().lower()
    model = (cfg.model or "").strip().lower()
    url = (cfg.base_url or "").strip().lower()

    if dialect in ("gemini_live", "gemini-live"):
        return "gemini_live"
    if dialect in ("openai_realtime", "openai-realtime", "realtime"):
        return "openai_realtime"

    if "bidigeneratecontent" in url or ("gemini" in model and ("-live" in model or "_live" in model or model.endswith("live"))):
        return "gemini_live"
    if (url.startswith(("ws://", "wss://")) and "/realtime" in url) or ("realtime" in model and "gemini" not in model):
        return "openai_realtime"
    return None


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def is_loopback_url(url: str) -> bool:
    return urlparse(url).hostname in _LOOPBACK_HOSTS


def ensure_loopback_no_proxy() -> None:
    """Keep system HTTP proxies away from explicitly local endpoints."""
    for key in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(key, "")
        items = [x.strip() for x in cur.split(",") if x.strip()]
        changed = False
        for host in _LOOPBACK_HOSTS:
            if host not in items:
                items.append(host)
                changed = True
        if changed:
            os.environ[key] = ",".join(items)


def resolve_ws_proxy(ws_url: str) -> str | None:
    """Resolve system/env proxy for WebSocket connections safely on Windows, macOS & Linux.

    On Windows 10/11 (Registry Internet Settings from Clash/v2rayN) and macOS, `getproxies()`
    often returns BOTH `socks` and `https`/`http`. Default `websockets` `proxy=True` prefers
    `socks`, which crashes with `ImportError: python-socks is required` when `python-socks`
    is not installed. Preferring `wss` -> `https` -> `http` uses stdlib HTTP CONNECT cleanly!
    """
    parsed = urlparse(ws_url)
    host = parsed.hostname
    if host in _LOOPBACK_HOSTS:
        return None
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    if host and urllib.request.proxy_bypass(f"{host}:{port}"):
        return None
    proxies = urllib.request.getproxies()
    for scheme in ("wss", "https", "http", "ws"):
        cand = (proxies.get(scheme) or "").strip()
        if cand:
            if cand.startswith("socks") and importlib.util.find_spec("python_socks") is None:
                continue
            return cand
    socks_cand = (proxies.get("socks") or "").strip()
    if socks_cand and importlib.util.find_spec("python_socks") is not None:
        if socks_cand.startswith("http://"):
            return "socks5h://" + socks_cand[7:]
        return socks_cand
    return None


def llm_auth_scope(cfg: LLMConfig) -> tuple[str, str]:
    """Keep credentials scoped to the selected protocol and configured service."""
    return resolve_realtime_provider(cfg) or "http", sanitize_ascii_field(cfg.base_url).rstrip("/")


def _realtime_model(cfg: LLMConfig, provider: str) -> str:
    model = sanitize_ascii_field(cfg.model)
    if model and model != "your-vision-model":
        return model
    return "gemini-2.0-flash-live-001" if provider == "gemini_live" else "gpt-4o-realtime-preview"


def _parse_llm_url(raw_url: str, provider: str | None = None) -> ParseResult:
    parsed = urlparse(raw_url)
    host = parsed.hostname
    schemes = {"http", "https", "ws", "wss"} if provider else {"http", "https"}
    if (
        parsed.scheme not in schemes
        or not host
        or parsed.port == 0
        or parsed.username is not None
        or parsed.fragment
    ):
        raise ValueError(f"Invalid {'Realtime' if provider else 'HTTP API'} base_url")
    if parsed.scheme in {"http", "ws"} and host not in _LOOPBACK_HOSTS:
        raise ValueError(f"{provider or 'HTTP API'} requires TLS for a non-loopback base_url")
    return parsed


def build_realtime_endpoint(cfg: LLMConfig, provider: str) -> tuple[str, dict[str, str]]:
    """Construct `(ws_url, headers)` for OpenAI Realtime or Google Gemini Live."""
    raw_url = sanitize_ascii_field(cfg.base_url)
    if not cfg.base_url:
        raw_url = "https://generativelanguage.googleapis.com" if provider == "gemini_live" else "https://api.openai.com"
    parsed = _parse_llm_url(raw_url, provider)
    token = cfg.api_key()
    query = parse_qsl(parsed.query, keep_blank_values=True)

    if provider == "gemini_live":
        if any(key.lower() == "key" for key, _ in query):
            raise ValueError("Gemini Live base_url must not contain an API key query parameter")
        if parsed.scheme not in ("ws", "wss"):
            if parsed.hostname != "generativelanguage.googleapis.com":
                raise ValueError("Gemini Live requires an explicit WebSocket base_url")
            parsed = parsed._replace(
                scheme="wss", path="/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
            )
        return parsed._replace(query=urlencode(query)).geturl(), {"x-goog-api-key": token} if token else {}

    # OpenAI Realtime (`/v1/realtime?model=...`)
    scheme = "ws" if parsed.scheme in ("http", "ws") else "wss"
    path = parsed.path.rstrip("/")
    if parsed.scheme in ("ws", "wss"):
        path = path or "/v1/realtime"
    elif not path.endswith("/realtime"):
        azure = "/openai/deployments/" in path
        path += "/realtime" if path.endswith("/v1") or azure else "/v1/realtime"
    if not any(key == "model" for key, _ in query):
        query.append(("model", _realtime_model(cfg, provider)))
    final_url = parsed._replace(scheme=scheme, path=path, query=urlencode(query)).geturl()
    headers = {"OpenAI-Beta": "realtime=v1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return final_url, headers


def validate_llm_base_url(cfg: LLMConfig) -> None:
    """Validate HTTP VLM and Realtime control endpoints before persisting settings."""
    provider = resolve_realtime_provider(cfg)
    if provider is not None:
        build_realtime_endpoint(cfg, provider)
        return
    _parse_llm_url(sanitize_ascii_field(cfg.base_url))


def build_realtime_system_prompt() -> str:
    return (
        "You are MiniSkydive, a real-time 7x24 desktop & mobile visual AI companion with direct GUI control.\n"
        "Output ONLY executable action lines (one command per line, NO markdown fences, NO prose explanations).\n"
        "All screen coordinates use a 0..1000 normalized grid where X is HORIZONTAL (0=left, 1000=right) "
        "and Y is VERTICAL (0=top, 1000=bottom).\n"
        "Allowed commands:\n"
        '  say "concise spoken/caption reply in user\'s language"\n'
        "  click X Y left\n"
        "  double_click X Y\n"
        "  right_click X Y\n"
        "  move X Y\n"
        "  drag X1 Y1 X2 Y2\n"
        "  scroll X Y DX DY\n"
        '  type "text to enter"\n'
        "  press ctrl+l\n"
        '  open_app "App Name"\n'
        '  open_url "https://..."\n'
        "  stroke X1 Y1 X2 Y2 X3 Y3 ...\n"
        "  circle CX CY R\n"
        '  label X Y "callout"\n'
        "  clear\n"
        "  wait 400\n"
        '  done "brief summary"\n'
        "  noop\n"
        "Rules:\n"
        "1. When answering a question or greeting without needing GUI clicks, emit `say \"...\"` followed by `done \"answered\"`.\n"
        "2. When performing GUI steps that change the screen (e.g. open_app, click), emit the immediate safe action(s) and stop so you can verify the updated screenshot on the next turn before emitting `done`.\n"
        "3. Always put horizontal X first and vertical Y second (`click X Y left`)."
    )


def _convert_norm1000_cmd_to_session_space(
    cmd: ActionCommand,
    frame: ScreenFrame | None,
    session_coord_space: str,
) -> ActionCommand:
    """Convert `0..1000` normalized model coordinates to pixel coordinates when session uses `coord_space='pixel'`."""
    if session_coord_space != "pixel":
        return cmd
    w = frame.width if frame and frame.width > 0 else 1280
    h = frame.height if frame and frame.height > 0 else 800

    def _mx(v: Any) -> int:
        f = float(v)
        # If model already emitted >1000 raw pixel, clamp within frame width
        if f > 1000.0:
            return max(0, min(w - 1, int(round(f))))
        return max(0, min(w - 1, int(round((max(0.0, min(1000.0, f)) / 1000.0) * max(1, w - 1)))))

    def _my(v: Any) -> int:
        f = float(v)
        if f > 1000.0:
            return max(0, min(h - 1, int(round(f))))
        return max(0, min(h - 1, int(round((max(0.0, min(1000.0, f)) / 1000.0) * max(1, h - 1)))))

    args = dict(cmd.args)
    if "x" in args and "y" in args and args["x"] is not None and args["y"] is not None:
        args["x"], args["y"] = _mx(args["x"]), _my(args["y"])
    if "x1" in args and "y1" in args:
        args["x1"], args["y1"] = _mx(args["x1"]), _my(args["y1"])
    if "x2" in args and "y2" in args:
        args["x2"], args["y2"] = _mx(args["x2"]), _my(args["y2"])
    if "cx" in args and "cy" in args:
        args["cx"], args["cy"] = _mx(args["cx"]), _my(args["cy"])
        if "r" in args:
            args["r"] = max(2, int(round(float(args["r"]) / 1000.0 * min(w, h))))
        if "rx" in args:
            args["rx"] = max(2, int(round(float(args["rx"]) / 1000.0 * w)))
        if "ry" in args:
            args["ry"] = max(2, int(round(float(args["ry"]) / 1000.0 * h)))
    if "points" in args and isinstance(args["points"], list):
        args["points"] = [(_mx(px), _my(py)) for px, py in args["points"]]
    return ActionCommand(verb=cmd.verb, args=args, raw=cmd.raw)


_NON_GUI_VERBS = {"say", "done", "noop", "clear", "pen", "marker", "label", "caption"}


class RealtimeSessionBridge:
    """Bidirectional WebSocket bridge connecting a `SkydiveAppSession` to OpenAI Realtime or Gemini Live."""

    def __init__(
        self,
        *,
        cfg_getter: Callable[[], LLMConfig],
        coord_space_getter: Callable[[], str],
        max_steps_getter: Callable[[], int],
        latest_frame_getter: Callable[[], ScreenFrame | None],
        fresh_frame_capturer: Callable[[int], Awaitable[ScreenFrame | None]],
        action_executor: Callable[[ActionCommand, ScreenFrame | None], Awaitable[ActionResult]],
        event_emitter: Callable[..., Awaitable[None]],
        label_setter: Callable[[str, str | None], Awaitable[None]],
        on_task_open: Callable[[str], Awaitable[None]],
        on_task_close: Callable[[str, str], Awaitable[None]],
        pcm24_to_16k: Callable[[bytes], bytes],
    ) -> None:
        self._get_cfg = cfg_getter
        self._get_coord_space = coord_space_getter
        self._get_max_steps = max_steps_getter
        self._get_latest_frame = latest_frame_getter
        self._capture_fresh = fresh_frame_capturer
        self._execute_action = action_executor
        self._emit = event_emitter
        self._set_label = label_setter
        self._open_task = on_task_open
        self._close_task = on_task_close
        self._pcm24_to_16k = pcm24_to_16k

        self.provider: str | None = None
        self._ws: Any = None
        self._conn_task: asyncio.Task[Any] | None = None
        self._ready = asyncio.Event()
        self._send_lock = asyncio.Lock()
        self._closed = False

        self._resume_handle: str | None = None
        self._conn_sig: tuple[str, str, str, str] | None = None
        self._openai_supports_image: bool = True
        self._last_openai_goal: str = ""
        self._openai_response_id: str | None = None
        self._last_video_sent_at: float = 0.0
        self._frame_dirty_for_openai: bool = True
        self._last_openai_frame_seq: int = -1

        # Current turn / multi-step task tracking
        self._line_buf: str = ""
        self._turn_acted_gui: bool = False
        self._turn_saw_terminal: bool = False
        self._step_count: int = 0
        self._turn_cancelled: bool = False
        self._active_turn_opened_task: bool = False
        self._gemini_transcript_buf: str = ""
        self._exec_queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._exec_worker_task: asyncio.Task[Any] | None = None
        self._turn_t0: float = 0.0
        self.last_ttft_ms: float | None = None

    def active_provider(self) -> str | None:
        return resolve_realtime_provider(self._get_cfg())

    def _config_signature(self, prov: str) -> tuple[str, str, str, str]:
        cfg = self._get_cfg()
        return prov, cfg.base_url, _realtime_model(cfg, prov), cfg.api_key() or ""

    async def on_config_updated(self) -> None:
        prov = self.active_provider()
        if self._conn_sig is not None and (prov is None or self._config_signature(prov) != self._conn_sig):
            await self._teardown_socket()
            self._conn_sig = None
            self._resume_handle = None

    async def ensure_connected(self) -> bool:
        prov = self.active_provider()
        if prov is None or self._closed:
            return False
        sig = self._config_signature(prov)
        if self._conn_sig == sig:
            if self._conn_task is None:  # Invalid endpoint: wait for settings to change.
                return False
            if self._ws is not None and not self._conn_task.done():
                return True
        else:
            self._resume_handle = None
        await self._teardown_socket()
        self.provider = prov
        self._conn_sig = sig
        self._openai_supports_image = True
        try:
            endpoint = build_realtime_endpoint(self._get_cfg(), prov)
        except ValueError:
            await self._emit("error", code="realtime", message=f"Invalid {prov} base URL. Check model settings.")
            return False
        self._conn_task = asyncio.create_task(self._connection_loop(sig, endpoint))
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=8.0)
            return self._ws is not None
        except TimeoutError:
            return False

    async def _teardown_socket(self) -> None:
        connection = self._conn_task
        self._conn_task = None
        self._ws = None
        self._ready.clear()
        if connection is not None:
            connection.cancel()  # The connection context manager closes its WebSocket.
        await self._reset_turn_state("connection_reset", "connection_reset")
        if connection is not None:
            await asyncio.gather(connection, return_exceptions=True)

    async def aclose(self) -> None:
        self._closed = True
        await self._teardown_socket()

    async def _ws_send(self, obj: dict[str, Any]) -> bool:
        ws = self._ws
        if ws is None:
            return False
        raw = json.dumps(obj, ensure_ascii=False)
        async with self._send_lock:
            try:
                await ws.send(raw)
                return True
            except Exception:
                return False

    def _reset_step(self, started_at: float = 0.0) -> None:
        self._turn_acted_gui = False
        self._turn_saw_terminal = False
        self._turn_t0 = started_at
        self.last_ttft_ms = None

    def _start_turn(self) -> None:
        self._turn_cancelled = False
        self._reset_step(time.perf_counter())

    async def _finish_task(self, outcome: str, reason: str) -> None:
        self._step_count = 0
        self._reset_step()
        if self._active_turn_opened_task:
            self._active_turn_opened_task = False
            await self._close_task(outcome, reason)

    async def _reset_turn_state(self, outcome: str, reason: str) -> None:
        # Retire the worker and its queue before yielding: it may be awaiting an
        # action acknowledgement or a fresh screenshot for the next GUI step.
        self._turn_cancelled = True
        self._line_buf = ""
        self._gemini_transcript_buf = ""
        self._last_openai_goal = ""
        self._openai_response_id = None
        self._exec_queue = asyncio.Queue()
        worker = self._exec_worker_task
        self._exec_worker_task = None
        if worker is not None:
            worker.cancel()
        await self._finish_task(outcome, reason)
        if worker is not None:
            await asyncio.gather(worker, return_exceptions=True)

    async def cancel_current(self, reason: str = "user_stop") -> None:
        await self._reset_turn_state("cancelled", reason)
        if self.provider == "openai_realtime" and self._ws is not None:
            await self._ws_send({"type": "response.cancel"})
            await self._ws_send({"type": "input_audio_buffer.clear"})

    async def push_audio_24k(self, pcm24k: bytes) -> None:
        if not pcm24k or not await self.ensure_connected():
            return
        if self.provider == "gemini_live":
            pcm16k = self._pcm24_to_16k(pcm24k)
            b64 = base64.b64encode(pcm16k).decode("ascii")
            await self._ws_send(
                {
                    "realtimeInput": {
                        "audio": {
                            "mimeType": "audio/pcm;rate=16000",
                            "data": b64,
                        }
                    }
                }
            )
        elif self.provider == "openai_realtime":
            b64 = base64.b64encode(pcm24k).decode("ascii")
            await self._ws_send({"type": "input_audio_buffer.append", "audio": b64})

    async def push_frame(self, frame: ScreenFrame, change_ratio: float = 0.0) -> None:
        self._frame_dirty_for_openai = True
        if self.active_provider() != "gemini_live":
            return
        now = time.monotonic()
        # Stream changed screen frames into Gemini Live at ~1.25 FPS (or 3s heartbeat)
        if change_ratio < 0.015 and (now - self._last_video_sent_at) < 3.0:
            return
        if (now - self._last_video_sent_at) < 0.75:
            return
        if not await self.ensure_connected():
            return
        self._last_video_sent_at = now
        b64 = base64.b64encode(frame.jpeg_bytes).decode("ascii")
        await self._ws_send(
            {
                "realtimeInput": {
                    "video": {
                        "mimeType": "image/jpeg",
                        "data": b64,
                    }
                }
            }
        )

    async def _attach_openai_screen_item_if_needed(self, frame: ScreenFrame | None, *, force: bool = False) -> None:
        if frame is None or not self._openai_supports_image:
            return
        if not force and not self._frame_dirty_for_openai and frame.seq == self._last_openai_frame_seq:
            return
        self._frame_dirty_for_openai = False
        self._last_openai_frame_seq = frame.seq
        await self._ws_send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_image",
                            "image_url": frame.data_url(),
                        },
                        {
                            "type": "input_text",
                            "text": f"[Live screen frame seq={frame.seq} ({frame.width}x{frame.height}); coordinates 0..1000]",
                        },
                    ],
                },
            }
        )

    async def _request_openai_response(self, text: str, image: str | None = None) -> None:
        content = [{"type": "input_text", "text": text}]
        if image is not None:
            content.insert(0, {"type": "input_image", "image_url": image})
        await self._ws_send(
            {
                "type": "conversation.item.create",
                "item": {"type": "message", "role": "user", "content": content},
            }
        )
        await self._ws_send({"type": "response.create", "response": {"modalities": ["text"]}})

    async def _request_gemini_response(self, text: str, frame: ScreenFrame | None) -> None:
        parts: list[dict[str, Any]] = []
        if frame is not None:
            b64 = base64.b64encode(frame.jpeg_bytes).decode("ascii")
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": b64}})
            self._last_video_sent_at = time.monotonic()
        parts.append({"text": text})
        await self._ws_send(
            {
                "clientContent": {
                    "turns": [{"role": "user", "parts": parts}],
                    "turnComplete": True,
                }
            }
        )

    async def submit_text(self, text: str) -> bool:
        goal = text.strip()
        if not goal:
            return False
        if match_instant_clear(goal):
            await self._emit("ink.draw", shape="clear", params={})
            return True
        if not await self.ensure_connected():
            if self._conn_task is not None:  # Invalid settings already emitted a specific error.
                await self._emit(
                    "error",
                    code="realtime",
                    message=f"Could not connect to {self.active_provider()} WebSocket endpoint.",
                )
            return False

        await self.cancel_current(reason="superseded_by_new_input")
        self._start_turn()
        self._active_turn_opened_task = True
        await self._open_task(goal)
        await self._set_label("Working", "Action")

        frame = self._get_latest_frame()
        prompt = f"User request: {goal}\nEmit executable action line(s) now."
        if self.provider == "openai_realtime":
            image = None
            if frame is not None and self._openai_supports_image:
                self._last_openai_goal = prompt
                image = frame.data_url()
                self._frame_dirty_for_openai = False
                self._last_openai_frame_seq = frame.seq
            await self._request_openai_response(prompt, image)
        else:
            await self._request_gemini_response(prompt, frame)
        return True

    def _queue_action(self, line: str | None) -> None:
        self._exec_queue.put_nowait(line)
        if self._exec_worker_task is None or self._exec_worker_task.done():
            self._exec_worker_task = asyncio.create_task(self._action_worker_loop())

    def _enqueue_text_delta(self, chunk: str) -> None:
        if self._turn_cancelled or not chunk:
            return
        if self.last_ttft_ms is None and self._turn_t0 > 0:
            self.last_ttft_ms = round((time.perf_counter() - self._turn_t0) * 1000.0, 1)
        self._line_buf += chunk
        while "\n" in self._line_buf:
            line, self._line_buf = self._line_buf.split("\n", 1)
            stripped = line.strip()
            if stripped:
                self._queue_action(stripped)

    def _enqueue_turn_complete(self) -> None:
        if self._turn_cancelled:
            return
        rem = self._line_buf.strip()
        self._line_buf = ""
        if rem:
            self._queue_action(rem)
        self._queue_action(None)  # sentinel marking end of model turn

    async def _action_worker_loop(self) -> None:
        while not self._turn_cancelled:
            item = await self._exec_queue.get()
            if item is None:
                await self._on_turn_finished()
                continue
            raw_line = item.strip().strip("`")
            if not raw_line or raw_line.lower() in ("plaintext", "text", "bash"):
                continue
            parsed = parse_action_line(raw_line)
            if parsed is None:
                continue
            verb = parsed.verb.lower()
            if verb in ("done", "noop"):
                self._turn_saw_terminal = True
            elif verb not in _NON_GUI_VERBS:
                self._turn_acted_gui = True

            if not self._active_turn_opened_task and verb != "noop":
                self._active_turn_opened_task = True
                await self._open_task("Realtime voice command")

            frame = self._get_latest_frame()
            mapped_cmd = _convert_norm1000_cmd_to_session_space(parsed, frame, self._get_coord_space())
            await self._execute_action(mapped_cmd, frame)

    async def _on_turn_finished(self) -> None:
        self._step_count += 1
        max_steps = max(1, self._get_max_steps())

        if self._turn_acted_gui and not self._turn_saw_terminal:
            if self._step_count >= max_steps:
                await self._finish_task("max_steps", "max_steps")
                await self._set_label("Listening", None)
                return

            # Closed-loop GUI continuation: pull fresh post-action confirmation screenshot & request next step!
            await self._set_label("Working", "Planning")
            cur_seq = (self._get_latest_frame().seq + 1) if self._get_latest_frame() else self._step_count
            fresh = await self._capture_fresh(cur_seq)
            next_frame = fresh or self._get_latest_frame()
            if self._turn_cancelled:
                return
            self._start_turn()
            await self._set_label("Working", "Action")
            cont_prompt = (
                f"[Step {self._step_count}/{max_steps} executed. Inspect the updated screen above: "
                'emit the next required action line(s), or `done "completed"` if the goal is achieved.]'
            )
            if self.provider == "openai_realtime":
                await self._attach_openai_screen_item_if_needed(next_frame, force=True)
                await self._request_openai_response(cont_prompt)
            elif self.provider == "gemini_live":
                await self._request_gemini_response(cont_prompt, next_frame)
            return

        await self._finish_task("completed", "completed")
        await self._set_label("Listening", None)

    async def _connection_loop(
        self, expected_sig: tuple[str, str, str, str], endpoint: tuple[str, dict[str, str]]
    ) -> None:
        import websockets

        provider, _, model, _ = expected_sig
        ws_url, headers = endpoint
        conn_params = inspect.signature(websockets.connect).parameters
        while not self._closed and self.active_provider() == provider and self._config_signature(provider) == expected_sig:
            ws_kwargs: dict[str, Any] = {"max_size": 24 * 1024 * 1024}
            if "additional_headers" in conn_params:
                ws_kwargs["additional_headers"] = headers
            elif "extra_headers" in conn_params:
                ws_kwargs["extra_headers"] = headers
            if "proxy" in conn_params:
                ws_kwargs["proxy"] = resolve_ws_proxy(ws_url)
            try:
                async with websockets.connect(ws_url, **ws_kwargs) as ws:
                    self._ws = ws
                    self._turn_cancelled = False
                    if provider == "openai_realtime":
                        await self._ws_send(
                            {
                                "type": "session.update",
                                "session": {
                                    "modalities": ["text"],
                                    "instructions": build_realtime_system_prompt(),
                                    "input_audio_format": "pcm16",
                                    "input_audio_transcription": {"model": "gpt-4o-mini-transcribe"},
                                    "turn_detection": {
                                        "type": "server_vad",
                                        "threshold": 0.55,
                                        "prefix_padding_ms": 250,
                                        "silence_duration_ms": 450,
                                    },
                                    "temperature": 0.6,
                                },
                            }
                        )
                        self._ready.set()
                        await self._consume_openai_realtime(ws)
                    else:
                        model_path = model if model.startswith("models/") else f"models/{model}"
                        setup_obj: dict[str, Any] = {
                            "model": model_path,
                            "generationConfig": {
                                "responseModalities": ["TEXT"],
                                "temperature": 0.2,
                            },
                            "systemInstruction": {
                                "parts": [{"text": build_realtime_system_prompt()}],
                            },
                            "inputAudioTranscription": {},
                            "contextWindowCompression": {"slidingWindow": {}},
                        }
                        if self._resume_handle:
                            setup_obj["sessionResumption"] = {"handle": self._resume_handle}
                        else:
                            setup_obj["sessionResumption"] = {}
                        await self._ws_send({"setup": setup_obj})
                        await self._consume_gemini_live(ws)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(
                    f"[REALTIME:{provider}] Connection error: {type(exc).__name__}",
                    flush=True,
                )
            finally:
                self._ws = None
            self._ready.set()  # unblock waiters on failed connections
            await self._reset_turn_state("cancelled", "connection_lost")
            await asyncio.sleep(1.5)

    async def _finish_openai_response(self, response: dict[str, Any]) -> None:
        if self._turn_cancelled or response.get("id") != self._openai_response_id:
            return
        status = response.get("status")
        if status == "completed":
            self._openai_response_id = None
            self._last_openai_goal = ""
            self._enqueue_turn_complete()
            return

        # Already dispatched complete lines cannot be undone. Discard the tail
        # and all pending actions, including any GUI continuation.
        outcome = "cancelled" if status == "cancelled" else "failed"
        reason = status if status in ("cancelled", "failed", "incomplete") else "invalid_status"
        await self._reset_turn_state(outcome, reason)
        if outcome == "failed":
            await self._emit("error", code="realtime", message=f"Realtime response: {reason}.")
        await self._set_label("Listening", None)

    async def _consume_openai_realtime(self, ws: Any) -> None:
        async for raw in ws:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            ev = json.loads(raw)
            etype = str(ev.get("type") or "")

            if etype == "input_audio_buffer.speech_started":
                await self.cancel_current(reason="barge_in")
                await self._emit("live.activity", who="user", active=True)
                await self._set_label("Listening", None)
                await self._attach_openai_screen_item_if_needed(self._get_latest_frame(), force=False)
            elif etype == "input_audio_buffer.speech_stopped":
                await self._emit("live.activity", who="user", active=False)
                self._start_turn()
            elif etype == "conversation.item.input_audio_transcription.completed":
                tr = str(ev.get("transcript") or "").strip()
                if not tr:
                    continue
                if not self._turn_cancelled and not self._turn_t0:
                    self._start_turn()
                await self._emit("live.transcript", role="user", text=tr, final=True)
                if not self._turn_cancelled and not self._active_turn_opened_task:
                    self._active_turn_opened_task = True
                    await self._open_task(tr)
            elif etype == "response.created" and not self._turn_cancelled:
                # Barge-in can deliver the previous response's final events after
                # the new task opened. Accept only the current response's stream.
                self._openai_response_id = (ev.get("response") or {}).get("id")
            elif etype in ("response.text.delta", "response.output_text.delta", "response.audio_transcript.delta"):
                if ev.get("response_id") == self._openai_response_id:
                    self._enqueue_text_delta(str(ev.get("delta") or ""))
            elif etype == "response.done":
                await self._finish_openai_response(ev.get("response") or {})
            elif etype == "error":
                err_obj = ev.get("error") or {}
                msg = str(err_obj.get("message") or ev.get("message") or "Realtime API error")
                if "input_image" in msg and self._openai_supports_image:
                    # Graceful downgrade for audio/text-only OpenAI Realtime deployments
                    self._openai_supports_image = False
                    if self._last_openai_goal:
                        prompt = self._last_openai_goal
                        self._last_openai_goal = ""
                        await self._request_openai_response(prompt)
                    continue
                if "cancel" not in msg.lower():
                    await self._emit("error", code="realtime", message=msg[:200])

    async def _consume_gemini_live(self, ws: Any) -> None:
        async for raw in ws:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            ev = json.loads(raw)

            if "setupComplete" in ev:
                self._ready.set()
                continue

            if "sessionResumptionUpdate" in ev:
                upd = ev["sessionResumptionUpdate"] or {}
                if upd.get("resumable") and upd.get("newHandle"):
                    self._resume_handle = str(upd["newHandle"])

            sc = ev.get("serverContent")
            if not isinstance(sc, dict):
                continue

            if sc.get("interrupted") is True:
                await self.cancel_current(reason="barge_in")
                continue

            in_tr = sc.get("inputTranscription")
            if isinstance(in_tr, dict) and in_tr.get("text"):
                self._gemini_transcript_buf += str(in_tr["text"])
                clean_tr = self._gemini_transcript_buf.strip()
                if clean_tr:
                    if not self._turn_t0:
                        self._start_turn()
                    is_fin = bool(in_tr.get("finished", False))
                    await self._emit("live.transcript", role="user", text=clean_tr, final=is_fin)
                    if is_fin:
                        self._gemini_transcript_buf = ""

            mt = sc.get("modelTurn")
            if isinstance(mt, dict):
                for part in mt.get("parts") or []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        self._enqueue_text_delta(part["text"])

            if sc.get("turnComplete") is True:
                tr_done = self._gemini_transcript_buf.strip()
                self._gemini_transcript_buf = ""
                if tr_done:
                    await self._emit("live.transcript", role="user", text=tr_done, final=True)
                self._enqueue_turn_complete()
