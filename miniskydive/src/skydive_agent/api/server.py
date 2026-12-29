# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Starlette HTTP + Full-Duplex WebSocket API for Skydive-Agent 7x24 runtime.

Supports strict multi-session isolation so multiple concurrent testers/clients never
share KV-cache history, screenshots, VAD state, or active tasks:
  - Pass `X-SkyDive-Session-Id: <id>` header, `?session_id=<id>` query param, or
    `"session_id": "<id>"` in JSON POST bodies to route to an isolated session runtime.
  - Omitting `session_id` routes to the default runtime (100% backward compatible).
  - `/v1/session` (native macOS App WebSocket) always allocates a fresh unique `s_<hex>`
    session with isolated memory, `runs/<session_id>/history.txt`, and dedup proxy bucket.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import os
import re
import signal
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from ..actions.android_executor import list_android_devices
from ..actions.executor import check_platform_permissions, normalize_device_target
from ..agent.prompts import system_prompt
from ..agent.runtime import SkyDiveRuntime
from ..config import AppConfig, LLMConfig, sanitize_ascii_field
from ..context.history_store import HistoryStore
from ..llm.realtime_bridge import llm_auth_scope, resolve_realtime_provider, validate_llm_base_url
from .console_ui import CONSOLE_HTML
from .effort import EffortSettings, model_command
from .security import LocalOriginGuard
from .skydive_session import SkydiveAppSession

_SAFE_SID_RE = re.compile(r"[^A-Za-z0-9._-]+")
_NO_STORE = {"Cache-Control": "no-store"}
_EFFORT_HTML_PATH = Path(__file__).with_name("effort.html")


def _sanitize_session_id(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _SAFE_SID_RE.sub("_", raw.strip()).strip(".")[:96]
    if not cleaned or cleaned in ("default", ".", ".."):
        return None
    return cleaned


def _apply_effort_to_runtime(runtime: SkyDiveRuntime, settings: EffortSettings) -> None:
    """Apply preferences to both the runtime config and its session LLM config."""
    settings.apply(runtime.cfg.llm)
    client_cfg = getattr(runtime.llm, "cfg", None)
    if isinstance(client_cfg, LLMConfig) and client_cfg is not runtime.cfg.llm:
        settings.apply(client_cfg)


class SessionManager:
    """Manages isolated `SkyDiveRuntime` instances keyed by `session_id`."""

    def __init__(self, base_runtime: SkyDiveRuntime, effort_settings: EffortSettings | None = None) -> None:
        self.base = base_runtime
        self.effort_settings = effort_settings
        self._sessions: dict[str, SkyDiveRuntime] = {}
        self._app_sessions: dict[str, SkydiveAppSession] = {}

    def get(self, session_id: str | None) -> SkyDiveRuntime:
        sid = _sanitize_session_id(session_id)
        if sid is None or sid == self.base.session_id:
            return self.base
        rt = self._sessions.get(sid)
        if rt is None:
            cfg = copy.deepcopy(self.base.cfg)
            session_llm = (
                self.base.llm.for_session(sid)
                if hasattr(self.base.llm, "for_session")
                else self.base.llm
            )
            rt = SkyDiveRuntime(
                cfg,
                llm=session_llm,
                asr=self.base.asr,
                executor=self.base.executor if self.base._custom_executor else None,
                history=HistoryStore(cfg.context.runs_dir, session_id=sid),
                frame_provider=self.base._frame_provider,
            )
            if self.effort_settings is not None:
                _apply_effort_to_runtime(rt, self.effort_settings)
            self._sessions[sid] = rt
        return rt

    def register_app_session(self, session: SkydiveAppSession) -> None:
        if self.effort_settings is not None:
            _apply_effort_to_runtime(session.runtime, self.effort_settings)
        self._app_sessions[session.session_id] = session

    def unregister_app_session(self, session_id: str) -> None:
        self._app_sessions.pop(session_id, None)

    async def delete(self, session_id: str) -> bool:
        sid = _sanitize_session_id(session_id)
        if sid is None:
            return False
        rt = self._sessions.pop(sid, None)
        if rt is None:
            return False
        await rt.aclose()
        return True

    def list_sessions(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [
            {
                "session_id": self.base.session_id,
                "kind": "default",
                "state": self.base._state,
                "tasks_processed": self.base._tasks_processed,
                "context": self.base.memory.stats(),
            }
        ]
        for sid, rt in self._sessions.items():
            out.append(
                {
                    "session_id": sid,
                    "kind": "api",
                    "state": rt._state,
                    "tasks_processed": rt._tasks_processed,
                    "context": rt.memory.stats(),
                }
            )
        for sid, sess in self._app_sessions.items():
            out.append(
                {
                    "session_id": sid,
                    "kind": "app",
                    "mode": sess.mode,
                    "live": sess.live_on,
                    "has_frame": sess.latest_app_frame is not None,
                    "frame_seq": sess.latest_app_seq,
                    "display_id": sess.display_id,
                    "state": sess.runtime._state,
                    "tasks_processed": sess.runtime._tasks_processed,
                    "context": sess.runtime.memory.stats(),
                }
            )
        return out

    def active_count(self) -> int:
        return 1 + len(self._sessions) + len(self._app_sessions)

    async def aclose_all(self) -> None:
        for sid in list(self._sessions.keys()):
            rt = self._sessions.pop(sid, None)
            if rt is not None:
                await rt.aclose()
        await self.base.aclose()


def _extract_session_id(conn: Request | WebSocket, body: dict[str, Any] | None = None) -> str | None:
    hdr = conn.headers.get("x-skydive-session-id")
    if hdr:
        return hdr
    qp = conn.query_params.get("session_id")
    if qp:
        return qp
    if isinstance(body, dict) and isinstance(body.get("session_id"), str):
        return body["session_id"]
    return None


def _is_loopback_request(req: Request | WebSocket) -> bool:
    host = (req.client.host if req.client else "") or ""
    return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost", "testclient")


def _local_effort_request(req: Request | WebSocket) -> bool:
    if not _is_loopback_request(req) or req.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
        return False
    origin = req.headers.get("origin")
    scheme = "https" if req.url.scheme in {"https", "wss"} else "http"
    return origin is None or origin == f"{scheme}://{req.url.netloc}"


def create_app(
    cfg: AppConfig | None = None,
    *,
    runtime: SkyDiveRuntime | None = None,
    force_dry_run: bool = False,
) -> Starlette:
    rt = runtime or SkyDiveRuntime(cfg)
    if force_dry_run:
        rt.set_mode(dry_run=True)
        rt.cfg.agent.allow_slow_bash = False
        rt.memory.system_prompt = system_prompt(False, coord_space=rt.cfg.agent.coord_space)
    effort_settings = EffortSettings(rt.cfg.llm)
    _apply_effort_to_runtime(rt, effort_settings)
    sessions = SessionManager(rt, effort_settings)

    def _all_runtimes() -> list[SkyDiveRuntime]:
        return [
            rt,
            *sessions._sessions.values(),
            *(sess.runtime for sess in sessions._app_sessions.values()),
        ]

    def _apply_all_efforts() -> None:
        for runtime in _all_runtimes():
            _apply_effort_to_runtime(runtime, effort_settings)

    def _save_effort(model: str, effort: str) -> None:
        effort_settings.save(model, effort)
        _apply_all_efforts()

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        _apply_all_efforts()
        if hasattr(rt.asr, "prewarm"):
            asyncio.create_task(_safe_prewarm(rt.asr))
        try:
            yield
        finally:
            await sessions.aclose_all()

    async def _safe_prewarm(asr_obj: Any) -> None:
        try:
            await asr_obj.prewarm()
        except Exception as exc:
            print(f"[ASR] Startup prewarm warning: {type(exc).__name__}", flush=True)

    async def health(req: Request) -> JSONResponse:
        target = sessions.get(_extract_session_id(req))
        data = target.status()
        data["active_sessions"] = sessions.active_count()
        return JSONResponse(data)

    async def get_config(_req: Request) -> JSONResponse:
        return JSONResponse(
            {
                "url": rt.cfg.llm.base_url,
                "model": rt.cfg.llm.model,
                "has_token": bool(rt.cfg.llm.api_key()),
                "asr_has_token": bool(rt.cfg.asr.api_key()),
                "virtual_cursor": bool(rt.cfg.agent.virtual_cursor),
                "realtime_provider": resolve_realtime_provider(rt.cfg.llm),
                "llm": {
                    "dialect": rt.cfg.llm.dialect,
                    "base_url": rt.cfg.llm.base_url,
                    "model": rt.cfg.llm.model,
                    "bridge_effort": rt.cfg.llm.bridge_effort,
                    "has_api_key": bool(rt.cfg.llm.api_key()),
                    "realtime_provider": resolve_realtime_provider(rt.cfg.llm),
                },
                "asr": {
                    "mode": rt.cfg.asr.mode,
                    "endpoint": rt.cfg.asr.endpoint,
                    "model": rt.cfg.asr.model,
                    "has_api_key": bool(rt.cfg.asr.api_key()),
                },
                "capture": {
                    "max_edge": int(rt.cfg.agent.watch_max_edge),
                    "jpeg_quality": int(rt.cfg.agent.jpeg_quality),
                },
            }
        )

    async def update_config(req: Request) -> JSONResponse:
        body = await req.json()
        llm_in = dict(body.get("llm")) if isinstance(body.get("llm"), dict) else {}
        asr_in = dict(body.get("asr")) if isinstance(body.get("asr"), dict) else {}
        # Support flat shorthand keys (`url`/`base_url`, `model`, `llm_api_key`/`token`/`api_key`, `asr_url`, `asr_model`, `asr_api_key`/`asr_token`)
        for src_k, dst_k in (
            ("url", "base_url"),
            ("base_url", "base_url"),
            ("model", "model"),
            ("llm_api_key", "api_key"),
            ("llm_token", "api_key"),
            ("token", "api_key"),
            ("api_key", "api_key"),
            ("dialect", "dialect"),
        ):
            if dst_k not in llm_in and src_k in body:
                llm_in[dst_k] = body[src_k]
        if "base_url" not in llm_in and "url" in llm_in:
            llm_in["base_url"] = llm_in["url"]
        if "api_key" not in llm_in and isinstance(llm_in.get("token"), str):
            llm_in["api_key"] = llm_in["token"]
        for src_k, dst_k in (
            ("asr_mode", "mode"),
            ("asr_url", "endpoint"),
            ("asr_endpoint", "endpoint"),
            ("asr_model", "model"),
            ("asr_token", "api_key"),
            ("asr_api_key", "api_key"),
        ):
            if dst_k not in asr_in and isinstance(body.get(src_k), str):
                asr_in[dst_k] = body[src_k]
        if "endpoint" not in asr_in and isinstance(asr_in.get("url"), str):
            asr_in["endpoint"] = asr_in["url"]
        if "api_key" not in asr_in and isinstance(asr_in.get("token"), str):
            asr_in["api_key"] = asr_in["token"]

        vcur_in = body.get("virtual_cursor")
        if vcur_in is None and isinstance(body.get("agent"), dict):
            vcur_in = body["agent"].get("virtual_cursor")

        cap_in = dict(body.get("capture")) if isinstance(body.get("capture"), dict) else {}
        if "max_edge" not in cap_in and body.get("watch_max_edge") is not None:
            cap_in["max_edge"] = body.get("watch_max_edge")
        if "jpeg_quality" not in cap_in and body.get("jpeg_quality") is not None:
            cap_in["jpeg_quality"] = body.get("jpeg_quality")

        llm_key = sanitize_ascii_field(llm_in["api_key"]) if isinstance(llm_in.get("api_key"), str) else None
        asr_key = asr_in["api_key"].strip() if isinstance(asr_in.get("api_key"), str) else None
        llm_dialect = llm_in["dialect"].strip() if isinstance(llm_in.get("dialect"), str) else ""
        llm_base_url = sanitize_ascii_field(llm_in["base_url"]).rstrip("/") if isinstance(llm_in.get("base_url"), str) else ""
        if "base_url" in llm_in and not llm_base_url:
            return JSONResponse({"error": "LLM base URL must not be empty"}, status_code=400)
        llm_model = sanitize_ascii_field(llm_in["model"]) if isinstance(llm_in.get("model"), str) else ""
        if "model" in llm_in and not llm_model:
            return JSONResponse({"error": "LLM model must not be empty"}, status_code=400)
        asr_endpoint = asr_in["endpoint"].strip() if isinstance(asr_in.get("endpoint"), str) else ""

        # Validate every session before changing credentials, capture settings or caches.
        updates = []
        for r in _all_runtimes():
            llm = r.cfg.llm
            # Validation needs only URL/dialect/model; never read ambient credentials here.
            candidate = replace(
                llm, dialect=llm_dialect or llm.dialect, base_url=llm_base_url or llm.base_url,
                model=llm_model or llm.model, api_key_cleared=True,
            )
            if llm_in:
                if not candidate.model:
                    return JSONResponse({"error": "LLM model must not be empty"}, status_code=400)
                try:
                    validate_llm_base_url(candidate)
                except ValueError:
                    return JSONResponse({"error": "Invalid LLM base URL"}, status_code=400)
            updates.append((r, candidate))

        for r, candidate in updates:
            asr_scope_before = r.cfg.asr.endpoint.strip().rstrip("/")
            if isinstance(vcur_in, bool):
                r.cfg.agent.virtual_cursor = vcur_in
            if cap_in.get("max_edge") is not None:
                try:
                    r.cfg.agent.watch_max_edge = max(640, min(3840, int(cap_in["max_edge"])))
                except (TypeError, ValueError):
                    pass
            if cap_in.get("jpeg_quality") is not None:
                try:
                    r.cfg.agent.jpeg_quality = max(30, min(95, int(cap_in["jpeg_quality"])))
                except (TypeError, ValueError):
                    pass
            if candidate.base_url != r.cfg.llm.base_url and hasattr(r.llm, "_dedup_checked"):
                r.llm._dedup_checked = False  # type: ignore[attr-defined]
                r.llm._dedup_enabled = False  # type: ignore[attr-defined]
                r.llm._uploaded_img_keys.clear()  # type: ignore[attr-defined]
            old_scope = llm_auth_scope(r.cfg.llm)
            new_scope = llm_auth_scope(candidate)
            key = llm_key
            if key is None and new_scope != old_scope:
                # Only completing the built-in HTTP default can inherit an unbound key.
                bind_default = old_scope == ("http", "") and new_scope == ("http", LLMConfig.base_url)
                key = (r.cfg.llm.api_key() or "") if bind_default else ""
            if key is not None:
                r.cfg.llm.api_key_value = key
                r.cfg.llm.api_key_cleared = not key
            r.cfg.llm.dialect = candidate.dialect
            r.cfg.llm.base_url = candidate.base_url
            r.cfg.llm.model = candidate.model
            client_cfg = getattr(r.llm, "cfg", None)
            if isinstance(client_cfg, LLMConfig) and client_cfg is not r.cfg.llm:
                client_cfg.dialect = r.cfg.llm.dialect
                client_cfg.base_url = r.cfg.llm.base_url
                client_cfg.model = r.cfg.llm.model
                client_cfg.api_key_value = r.cfg.llm.api_key_value
                client_cfg.api_key_cleared = r.cfg.llm.api_key_cleared
            if isinstance(asr_in.get("mode"), str) and asr_in["mode"].strip():
                r.cfg.asr.mode = asr_in["mode"].strip()
            if asr_endpoint:
                r.cfg.asr.endpoint = asr_endpoint
            if isinstance(asr_in.get("model"), str) and asr_in["model"].strip():
                r.cfg.asr.model = asr_in["model"].strip()
            if asr_key is not None or r.cfg.asr.endpoint.strip().rstrip("/") != asr_scope_before:
                r.cfg.asr.api_key_value = asr_key or ""
                r.cfg.asr.api_key_cleared = not asr_key
        _apply_all_efforts()
        for sess in list(sessions._app_sessions.values()):
            await sess.notify_config_updated()
        if rt.cfg.asr.mode.strip().lower() == "local" and hasattr(rt.asr, "prewarm"):
            asyncio.create_task(_safe_prewarm(rt.asr))
        return await get_config(req)

    async def list_sessions(_req: Request) -> JSONResponse:
        return JSONResponse({"sessions": sessions.list_sessions(), "count": sessions.active_count()})

    async def delete_session(req: Request) -> JSONResponse:
        sid = req.path_params.get("session_id", "")
        removed = await sessions.delete(sid)
        return JSONResponse({"ok": True, "session_id": sid, "deleted": removed})

    async def context_stats(req: Request) -> JSONResponse:
        target = sessions.get(_extract_session_id(req))
        return JSONResponse(target.memory.stats())

    async def context_clear(req: Request) -> JSONResponse:
        body: dict[str, Any] = {}
        try:
            raw = await req.body()
            if raw:
                body = json.loads(raw)
        except Exception:
            body = {}
        target = sessions.get(_extract_session_id(req, body))
        target.memory.clear()
        target._initial_frame_recorded = False
        return JSONResponse({"ok": True, "session_id": target.session_id, "context": target.memory.stats()})

    async def history_tail(req: Request) -> PlainTextResponse:
        target = sessions.get(_extract_session_id(req))
        n = int(req.query_params.get("lines", "80"))
        return PlainTextResponse(target.history.read_tail(max_lines=n))

    async def input_frame(req: Request) -> JSONResponse:
        body = await req.json()
        target = sessions.get(_extract_session_id(req, body))
        raw_b64 = body.get("image_base64") or body.get("jpeg_base64")
        if not isinstance(raw_b64, str) or not raw_b64:
            return JSONResponse({"error": "missing image_base64"}, status_code=400)
        try:
            data = base64.b64decode(raw_b64)
        except Exception:
            return JSONResponse({"error": "invalid base64 image"}, status_code=400)
        frame = target.update_frame(
            data,
            int(body.get("width", 1280)),
            int(body.get("height", 720)),
            mime_type=str(body.get("mime_type", "image/jpeg")),
            label=str(body.get("label", "api_frame")),
        )
        return JSONResponse(
            {
                "ok": True,
                "session_id": target.session_id,
                "seq": frame.seq,
                "ts": frame.ts_str,
                "saved_path": frame.saved_path,
            }
        )

    async def input_text(req: Request) -> JSONResponse:
        body = await req.json()
        target = sessions.get(_extract_session_id(req, body))
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return JSONResponse({"error": "missing non-empty text"}, status_code=400)
        if model_command(text):
            return JSONResponse({"error": "请在本机应用会话中发送模型命令。"}, status_code=400)
        wait = bool(body.get("wait", True))
        if isinstance(body.get("image_base64"), str) and body["image_base64"]:
            target.update_frame(
                base64.b64decode(body["image_base64"]),
                int(body.get("width", 1280)),
                int(body.get("height", 720)),
                mime_type=str(body.get("mime_type", "image/jpeg")),
                label="inline_input",
            )
        result = await target.submit_text(text, source="text", wait=wait)
        if isinstance(result, dict):
            result.setdefault("session_id", target.session_id)
        return JSONResponse(result)

    async def input_audio(req: Request) -> JSONResponse:
        body = await req.json()
        target = sessions.get(_extract_session_id(req, body))
        pcm_b64 = body.get("pcm16_base64")
        flush = bool(body.get("flush", False))
        rate = int(body.get("sample_rate", target.cfg.vad.sample_rate))
        triggered: list[dict[str, Any]] = []
        if isinstance(pcm_b64, str) and pcm_b64:
            triggered.extend(await target.feed_audio_pcm(base64.b64decode(pcm_b64), sample_rate=rate))
        if flush:
            triggered.extend(await target.flush_audio(sample_rate=rate))
        return JSONResponse(
            {
                "ok": True,
                "session_id": target.session_id,
                "in_speech": target.vad.in_speech,
                "triggered": triggered,
            }
        )

    async def control_stop(req: Request) -> JSONResponse:
        body: dict[str, Any] = {}
        try:
            raw = await req.body()
            if raw:
                body = json.loads(raw)
        except Exception:
            body = {}
        target = sessions.get(_extract_session_id(req, body))
        await target.stop_current(reason="api_stop")
        return JSONResponse({"ok": True, "session_id": target.session_id, "status": target.status()})

    async def stream_ws(ws: WebSocket) -> None:
        await ws.accept()
        target = sessions.get(_extract_session_id(ws))
        q = target.subscribe()

        async def pump() -> None:
            try:
                while True:
                    ev = await q.get()
                    await ws.send_json(ev.to_dict())
            except asyncio.CancelledError:
                raise
            except Exception:
                return

        sender = asyncio.create_task(pump())
        try:
            await ws.send_json({"type": "hello", "data": target.status()})
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await target.feed_audio_pcm(msg["bytes"])
                elif msg.get("text") is not None:
                    try:
                        payload = json.loads(msg["text"])
                    except json.JSONDecodeError:
                        await ws.send_json({"type": "error", "data": {"message": "invalid JSON"}})
                        continue
                    kind = payload.get("type")
                    if kind == "text":
                        text = str(payload.get("text", "")).strip()
                        if model_command(text):
                            await ws.send_json({"type": "error", "data": {"message": "请在本机应用会话中发送模型命令。"}})
                        elif text:
                            await target.submit_text(text, source="ws_text", wait=False)
                    elif kind == "frame":
                        raw = payload.get("image_base64")
                        if isinstance(raw, str) and raw:
                            target.update_frame(
                                base64.b64decode(raw),
                                int(payload.get("width", 1280)),
                                int(payload.get("height", 720)),
                                mime_type=str(payload.get("mime_type", "image/jpeg")),
                                label="ws_frame",
                            )
                    elif kind == "audio_flush":
                        await target.flush_audio(sample_rate=int(payload.get("sample_rate", target.cfg.vad.sample_rate)))
                    elif kind == "stop":
                        await target.stop_current(reason="ws_stop")
                    elif kind == "ping":
                        await ws.send_json({"type": "pong", "data": target.status()})
        except WebSocketDisconnect:
            pass
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
            target.unsubscribe(q)

    async def skydive_session_ws(ws: WebSocket) -> None:
        def effort_command(text: str, runtime: SkyDiveRuntime) -> str | None:
            if not _local_effort_request(ws):
                return "只允许本机访问模型设置" if model_command(text) else None
            speed = getattr(runtime.llm, "bridge_speed", None)
            return effort_settings.command(text, runtime.cfg.llm, _save_effort, speed)

        session = SkydiveAppSession(
            ws,
            rt,
            effort_command=effort_command,
            force_dry_run=force_dry_run,
        )
        sessions.register_app_session(session)
        try:
            await session.run()
        finally:
            sessions.unregister_app_session(session.session_id)

    async def console_page(_req: Request) -> HTMLResponse:
        return HTMLResponse(CONSOLE_HTML)

    async def effort_page(req: Request) -> Response:
        if not _local_effort_request(req):
            return PlainTextResponse("只允许本机访问推理强度设置", status_code=403, headers=_NO_STORE)
        html = await asyncio.to_thread(_EFFORT_HTML_PATH.read_text, encoding="utf-8")
        return HTMLResponse(html, headers=_NO_STORE)

    def _effort_status_response() -> JSONResponse:
        return JSONResponse(effort_settings.status(rt.cfg.llm), headers=_NO_STORE)

    async def get_effort(req: Request) -> JSONResponse:
        if not _local_effort_request(req):
            return JSONResponse({"error": "只允许本机访问推理强度设置"}, status_code=403, headers=_NO_STORE)
        return _effort_status_response()

    async def save_effort(req: Request) -> JSONResponse:
        if not _local_effort_request(req):
            return JSONResponse({"error": "只允许本机访问推理强度设置"}, status_code=403, headers=_NO_STORE)
        content_type = req.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return JSONResponse(
                {"error": "Content-Type 必须为 application/json"},
                status_code=400,
                headers=_NO_STORE,
            )
        try:
            body = await req.json()
        except (ValueError, RecursionError):
            return JSONResponse({"error": "请求正文不是有效的 JSON"}, status_code=400, headers=_NO_STORE)
        if (
            not isinstance(body, dict)
            or set(body) != {"model", "effort"}
            or not isinstance(body.get("model"), str)
            or not isinstance(body.get("effort"), str)
        ):
            return JSONResponse(
                {"error": "请求必须且只能包含 model 和 effort 两个字符串字段"},
                status_code=400,
                headers=_NO_STORE,
            )
        try:
            _save_effort(body["model"], body["effort"])
        except ValueError:
            return JSONResponse({"error": "此模型不支持该推理强度"}, status_code=400, headers=_NO_STORE)
        except OSError:
            return JSONResponse({"error": "无法保存推理强度设置"}, status_code=400, headers=_NO_STORE)
        except Exception:
            return JSONResponse({"error": "保存推理强度设置失败"}, status_code=400, headers=_NO_STORE)
        return _effort_status_response()

    async def get_device(req: Request) -> JSONResponse:
        cfg_a = rt.cfg.agent
        resolved = normalize_device_target(cfg_a.device_target)
        want_adb = (resolved == "android") or (req.query_params.get("scan_adb") in ("1", "true", "yes"))
        adb_devs = await asyncio.to_thread(list_android_devices, cfg_a.adb_path) if want_adb else []
        perms = await asyncio.to_thread(
            check_platform_permissions,
            target=resolved,
            adb_serial=cfg_a.adb_serial,
            adb_path=cfg_a.adb_path,
        )
        return JSONResponse({
            "configured_target": cfg_a.device_target,
            "resolved_target": resolved,
            "adb_serial": cfg_a.adb_serial,
            "adb_devices": adb_devs,
            "permissions": perms,
        })

    async def set_device(req: Request) -> JSONResponse:
        try:
            body = await req.json()
        except Exception:
            body = {}
        if "device_target" in body and isinstance(body["device_target"], str):
            val = body["device_target"].strip().lower()
            if val == "phone":
                val = "android"
            if val in ("auto", "macos", "windows", "linux", "android"):
                rt.cfg.agent.device_target = val
        if "adb_serial" in body and isinstance(body["adb_serial"], str):
            rt.cfg.agent.adb_serial = body["adb_serial"].strip()
        if not rt._custom_executor:
            rt.executor = rt._build_default_executor()
        # Propagate updated target/serial to all live app/console sessions
        for sess in list(sessions._app_sessions.values()):
            sess.runtime.cfg.agent.device_target = rt.cfg.agent.device_target
            sess.runtime.cfg.agent.adb_serial = rt.cfg.agent.adb_serial
            sess._local_watch_prev_gray = None
            if rt._resolved_target() == "android":
                sess.latest_app_frame = None
                sess._last_app_frame_at = 0.0
        return await get_device(req)

    async def device_screenshot(_req: Request) -> Response:
        # Serve live JPEG from the active device target (Phone via ADB, Windows, or macOS)
        for sess in list(sessions._app_sessions.values()):
            if sess._resolved_target() != "android" and sess.latest_app_frame is not None:
                return Response(sess.latest_app_frame.jpeg_bytes, media_type="image/jpeg")
        try:
            frame = await asyncio.to_thread(
                rt._capture_native_screen,
                max_edge=max(640, rt.cfg.agent.watch_max_edge),
                jpeg_quality=58,
                seq=0,
            )
            return Response(frame.jpeg_bytes, media_type="image/jpeg")
        except Exception:
            if rt.latest_frame is not None:
                return Response(rt.latest_frame.jpeg_bytes, media_type="image/jpeg")
            from PIL import Image
            import io

            im = Image.new("RGB", (640, 400), (18, 24, 38))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=60)
            return Response(buf.getvalue(), media_type="image/jpeg")

    async def shutdown_server(req: Request) -> JSONResponse:
        if not _is_loopback_request(req):
            return JSONResponse({"ok": False, "error": "loopback_only"}, status_code=403)
        try:
            body = await req.json()
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        exclude_sid = str(body.get("exclude_session") or "").strip()
        force = bool(body.get("force", False))
        other_app = [sid for sid in sessions._app_sessions if sid != exclude_sid]
        other_api = [sid for sid in sessions._sessions if sid != exclude_sid]
        if (other_app or other_api) and not force:
            return JSONResponse(
                {
                    "ok": False,
                    "reason": "other_active_sessions",
                    "active_app_sessions": len(other_app),
                    "active_api_sessions": len(other_api),
                },
                status_code=409,
            )

        hook = getattr(app.state, "shutdown_hook", None)
        if callable(hook):
            hook()
        else:
            def _terminate() -> None:
                try:
                    signal.raise_signal(signal.SIGINT)
                except Exception:
                    os._exit(0)

            asyncio.get_running_loop().call_later(0.08, _terminate)
        return JSONResponse({"ok": True, "shutting_down": True})

    app = Starlette(
        routes=[
            Route("/console", console_page, methods=["GET"]),
            Route("/phone", console_page, methods=["GET"]),
            Route("/effort", effort_page, methods=["GET"]),
            Route("/health", health, methods=["GET"]),
            Route("/v1/shutdown", shutdown_server, methods=["POST"]),
            Route("/v1/device", get_device, methods=["GET"]),
            Route("/v1/device", set_device, methods=["POST"]),
            Route("/v1/device/screenshot.jpg", device_screenshot, methods=["GET"]),
            Route("/v1/config", get_config, methods=["GET"]),
            Route("/v1/config", update_config, methods=["POST"]),
            Route("/v1/effort", get_effort, methods=["GET"]),
            Route("/v1/effort", save_effort, methods=["POST"]),
            Route("/v1/sessions", list_sessions, methods=["GET"]),
            Route("/v1/sessions/{session_id}", delete_session, methods=["DELETE"]),
            Route("/v1/context", context_stats, methods=["GET"]),
            Route("/v1/context/clear", context_clear, methods=["POST"]),
            Route("/v1/history", history_tail, methods=["GET"]),
            Route("/v1/input/frame", input_frame, methods=["POST"]),
            Route("/v1/input/text", input_text, methods=["POST"]),
            Route("/v1/input/audio", input_audio, methods=["POST"]),
            Route("/v1/control/stop", control_stop, methods=["POST"]),
            WebSocketRoute("/v1/stream", stream_ws),
            WebSocketRoute("/v1/session", skydive_session_ws),
        ],
        lifespan=lifespan,
        # Must wrap every route (HTTP and WebSocket): rejects cross-site browser requests and
        # DNS-rebinding Host headers before they can change the config or submit instructions.
        middleware=[
            Middleware(
                LocalOriginGuard,
                allowed_hosts=rt.cfg.server.allowed_hosts,
                allowed_origins=rt.cfg.server.allowed_origins,
            )
        ],
    )
    app.state.runtime = rt
    app.state.sessions = sessions
    return app
