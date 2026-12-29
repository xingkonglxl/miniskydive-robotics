# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Safety and transport helpers shared by the native desktop clients."""

from __future__ import annotations

import argparse
import json
import socket
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import LLMConfig, sanitize_ascii_field
from ..llm.realtime_bridge import is_loopback_url, llm_auth_scope, validate_llm_base_url
from ..types import ActionCommand
from .parser import parse_action_line

NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

DEFAULT_HTTP_PROTOCOL = (LLMConfig.base_url, LLMConfig.model)
LLM_PROTOCOL_DEFAULTS: dict[str, tuple[str, str]] = {
    "deepseek": DEFAULT_HTTP_PROTOCOL,
    "openai": DEFAULT_HTTP_PROTOCOL,
    "openai_realtime": ("wss://api.openai.com/v1/realtime", "gpt-4o-realtime-preview"),
    "gemini_live": (
        "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
        "gemini-2.0-flash-live-001",
    ),
}
LLM_PROTOCOL_CHOICES = (
    ("HTTP VLM", "deepseek"),
    ("OpenAI HTTP", "openai"),
    ("OpenAI Realtime", "openai_realtime"),
    ("Gemini Live", "gemini_live"),
)
DEVICE_TARGET_CHOICES = ("auto", "macos", "windows", "linux", "android")

_WIRE_ACTIONS = {
    "move", "click", "double_click", "right_click", "drag", "scroll", "mouse_down", "mouse_up",
    "type", "press", "hotkey", "wait", "done", "noop",
}


def _parse_wire_action(line: str, target: Any) -> ActionCommand | None:
    # The native protocol accepts plain commands, not model-only JSON or tool calls.
    if not line or line.split(maxsplit=1)[0] not in _WIRE_ACTIONS:
        return None
    if target is not None and not isinstance(target, dict):
        return None
    try:
        parsed = parse_action_line(line)
    except (ValueError, OverflowError):
        return None
    if parsed is not None and parsed.verb in ("press", "hotkey") and not parsed.args.get("keys"):
        return None
    return parsed


def desktop_argument_parser(platform: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=f"MiniSkydive Native {platform} Companion", allow_abbrev=False)
    ap.add_argument("--url", default="ws://127.0.0.1:8790/v1/session")
    ap.add_argument("--max-edge", type=int, default=1280)
    ap.add_argument("--owns-backend", action="store_true", help="Shut down launcher-spawned local backend on Quit if no other sessions are active")
    ap.add_argument("--fresh-backend", action="store_true", help="Restore saved backend settings into the newly spawned runtime")
    ap.add_argument("--target", choices=DEVICE_TARGET_CHOICES, help="Override the saved control target for this launch")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="live", action="store_false", default=False, help="Preview actions without controlling the desktop (default)")
    mode.add_argument("--live", action="store_true", help="Explicitly allow real desktop actions")
    return ap


def asr_endpoint_key(value: Any) -> str:
    """Normalize an ASR endpoint for credential binding."""
    return sanitize_ascii_field(str(value or "")).rstrip("/")


def sync_protocol_defaults(dialect: str, entries: Any) -> None:
    """Replace untouched protocol fields with the selected dialect defaults."""
    defaults = LLM_PROTOCOL_DEFAULTS.get(dialect, DEFAULT_HTTP_PROTOCOL)
    for index, entry in enumerate(entries):
        current = entry.get().strip()
        if not current or any(current == pair[index] for pair in LLM_PROTOCOL_DEFAULTS.values()):
            entry.delete(0, "end")
            entry.insert(0, defaults[index])


def llm_settings_scope(dialect: str, url: str, model: str) -> tuple[str, str]:
    return llm_auth_scope(LLMConfig(dialect=dialect, base_url=url, model=model))


def build_settings_payload(
    *,
    dialect: str,
    url: str,
    model: str,
    virtual_cursor: bool,
    asr_mode: str,
    api_key: str,
    asr_key: str,
    asr_endpoint: str,
    initial_llm_scope: tuple[str, str],
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate settings widgets and build the flat, credential-bound save payload."""
    clean_url = sanitize_ascii_field(url)
    if not clean_url:
        return None, "Enter an API base URL before saving."
    clean_model = sanitize_ascii_field(model)
    if not clean_model:
        return None, "Enter a model ID before saving."
    candidate = LLMConfig(dialect=dialect, base_url=clean_url, model=clean_model, api_key_cleared=True)
    try:
        validate_llm_base_url(candidate)
    except ValueError as exc:
        return None, str(exc)
    clean_key = sanitize_ascii_field(api_key)
    clean_asr_key = sanitize_ascii_field(asr_key)
    clean_asr_endpoint = asr_endpoint_key(asr_endpoint)
    if (asr_mode != "local" or clean_asr_key) and not clean_asr_endpoint:
        return None, "Enter a Remote ASR Endpoint before saving its API key."

    payload: dict[str, Any] = {
        "dialect": dialect,
        "url": clean_url,
        "model": clean_model,
        "virtual_cursor": virtual_cursor,
        "asr_mode": asr_mode,
        "asr_endpoint": clean_asr_endpoint,
    }
    if clean_key or llm_auth_scope(candidate) != initial_llm_scope:
        payload["token"] = clean_key
    if clean_asr_key:
        payload["asr_api_key"] = clean_asr_key
    elif not clean_asr_endpoint:
        payload["asr_api_key"] = ""
    return payload, None


def _get_json(url: str, opener: Any, timeout: float = 2.0) -> Any:
    with opener.open(url, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw) if raw else {}


def probe_backend_port(port: int) -> int:
    """Return 0 for a healthy backend, 10 for a free port, and 20 when occupied."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            pass
    except ConnectionRefusedError:
        return 10
    try:
        payload = _get_json(f"http://127.0.0.1:{port}/health", NO_PROXY_OPENER, timeout=1.0)
        healthy = (
            isinstance(payload, dict)
            and isinstance(payload.get("session_id"), str)
            and type(payload.get("uptime_s")) in (int, float)
            and isinstance(payload.get("state"), str)
            and type(payload.get("active_sessions")) is int
        )
        return 0 if healthy else 20
    except Exception:
        return 20


def _post_json(
    http_base: str,
    path: str,
    payload: dict[str, Any],
    opener: Any,
    *,
    timeout: float = 3.0,
) -> None:
    request = urllib.request.Request(
        f"{http_base}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(request, timeout=timeout) as response:
        response.read()


def load_settings_dialog_state(
    http_base: str,
    *,
    saved_loader: Callable[[], dict[str, Any]],
    default_target: str,
    opener: Any,
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Fetch backend config/device state with a saved-settings fallback."""
    try:
        cfg_data = _get_json(f"{http_base}/v1/config", opener)
        dev_data = _get_json(f"{http_base}/v1/device", opener)
        if not isinstance(cfg_data, dict) or not isinstance(dev_data, dict):
            raise ValueError("invalid settings response")
        return cfg_data, dev_data, True
    except Exception:
        saved = saved_loader()
        cfg_data = {
            "url": saved.get("url", ""),
            "model": saved.get("model", ""),
            "llm": {"dialect": saved.get("dialect", "deepseek")},
            "asr": {
                "mode": saved.get("asr_mode", "local"),
                "endpoint": saved.get("asr_endpoint", ""),
            },
        }
        return cfg_data, {"configured_target": saved.get("device_target", default_target)}, False


def load_settings(path: Path) -> dict[str, Any]:
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_settings(path: Path, data: dict[str, Any]) -> None:
    """Atomically merge settings while dropping credentials bound to old scopes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_settings(path)
    update = {k: v for k, v in data.items() if v is not None}

    if "url" in update:
        old_url = sanitize_ascii_field(str(existing.get("url") or "")).rstrip("/")
        new_url = sanitize_ascii_field(str(update["url"] or "")).rstrip("/")
        if not new_url or new_url != old_url:
            existing.pop("token", None)

    if "asr_endpoint" in update:
        old_endpoint = asr_endpoint_key(existing.get("asr_endpoint"))
        new_endpoint = asr_endpoint_key(update["asr_endpoint"])
        update["asr_endpoint"] = new_endpoint
        if not new_endpoint or new_endpoint != old_endpoint:
            existing.pop("asr_api_key", None)

    existing.update(update)
    if "asr_api_key" in existing and not str(existing["asr_api_key"] or "").strip():
        existing.pop("asr_api_key", None)
    if existing.get("asr_api_key") and not asr_endpoint_key(existing.get("asr_endpoint")):
        existing.pop("asr_api_key", None)

    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.touch(mode=0o600)
        staged.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staged.replace(path)


def hydrate_backend_settings(
    settings_path: Path,
    http_base: str,
    *,
    fresh_backend: bool = False,
    target: str | None = None,
    opener: Any,
) -> tuple[str | None, bool]:
    """Restore local preferences, returning ``(warning, applied)``."""
    if not is_loopback_url(http_base):
        return None, False

    saved = load_settings(settings_path)
    effective_target = target or str(saved.get("device_target") or "").strip().lower()
    if effective_target in DEVICE_TARGET_CHOICES:
        # Apply the selected target before config/session setup and let failures
        # propagate so network reconnect cannot enter live mode on the wrong target.
        _post_json(http_base, "/v1/device", {"device_target": effective_target}, opener)

    if not saved:
        return None, True

    saved_mode = str(saved.get("asr_mode") or "").strip().lower()
    saved_endpoint = asr_endpoint_key(saved.get("asr_endpoint"))
    saved_key = sanitize_ascii_field(str(saved.get("asr_api_key") or ""))
    server_endpoint: str | None = None
    remote_key = bool(saved_key) and saved_mode in ("http", "ws", "auto")
    if remote_key and saved_endpoint and not fresh_backend:
        try:
            live_cfg = _get_json(f"{http_base}/v1/config", opener)
            asr_cfg = live_cfg.get("asr") if isinstance(live_cfg, dict) else None
            if isinstance(asr_cfg, dict):
                server_endpoint = asr_endpoint_key(asr_cfg.get("endpoint"))
        except Exception:
            pass

    # A fresh backend may be populated from local settings. On a shared backend, only
    # forward a remote key to the endpoint it is already bound to, leaving local
    # settings untouched when the endpoints differ.
    cfg_payload: dict[str, Any] = {}
    if saved.get("dialect"):
        cfg_payload["dialect"] = str(saved["dialect"])
    url = sanitize_ascii_field(str(saved.get("url") or ""))
    if url:
        cfg_payload["url"] = url
        if "token" in saved:
            cfg_payload["token"] = sanitize_ascii_field(str(saved.get("token") or ""))
    model = sanitize_ascii_field(str(saved.get("model") or ""))
    if model:
        cfg_payload["model"] = model
    if "virtual_cursor" in saved:
        cfg_payload["virtual_cursor"] = bool(saved["virtual_cursor"])

    asr: dict[str, Any] = {}
    if not remote_key or (saved_endpoint and (fresh_backend or saved_endpoint == server_endpoint)):
        if saved_mode:
            asr["mode"] = saved_mode
        if saved_endpoint and (not saved_key or remote_key):
            cfg_payload["asr_endpoint"] = saved_endpoint
        if remote_key:
            asr["api_key"] = saved_key
    if asr:
        cfg_payload["asr"] = asr

    warnings: list[str] = []
    if saved_key and not saved_endpoint:
        try:
            save_settings(settings_path, {"asr_api_key": ""})
        except Exception as exc:
            warnings.append(f"credential cleanup: {exc}")

    applied = True
    if cfg_payload:
        try:
            _post_json(http_base, "/v1/config", cfg_payload, opener)
        except Exception as exc:
            warnings.append(str(exc))
            applied = False

    return "; ".join(warnings) or None, applied


class ClientTransportMixin:
    """Shared transport behavior for the Linux and Windows desktop clients."""

    _offline_caption_suffix = ""
    _settings_opener = NO_PROXY_OPENER
    _settings_log_prefix: str
    _shutdown_notice_prefix = ""
    _ripple = False
    _uipi_hint = ""
    session_id = ""
    _drive_confirmed = False

    @property
    def drive_enabled(self) -> bool:
        return self.drive_consent is True and self._drive_confirmed

    def _set_session(self, data: dict[str, Any] | None) -> None:
        """A drive grant is valid only on the socket that negotiated it."""
        was_enabled = self.drive_enabled
        payload = data if isinstance(data, dict) else {}
        session = payload.get("session")
        locked = payload.get("drive_locked")
        self.session_id = session.strip() if isinstance(session, str) else ""
        self._drive_confirmed = bool(self.session_id) and payload.get("mode") == "drive" and locked is False
        if self.drive_enabled != was_enabled:
            self.ui_queue.put(("mode", "DRIVE" if self.drive_enabled else "DRY-RUN"))
        if data is not None and self.drive_consent and not self.drive_enabled:
            reason = "backend locked Drive" if locked is True else "backend did not confirm Drive"
            self.ui_queue.put(("say", f"Dry-run only: {reason}."))

    def _build_status_labels(self, bar: Any, font: str) -> None:
        # Keep the effective mode visible even as the microphone/task status changes.
        labels = self.tk.Frame(bar, bg="#111622")
        labels.pack(side="left", padx=(0, self._sp(6)))
        self.state_lbl = self.tk.Label(
            labels, text="CONNECTING", fg="#E2E8F0", bg="#111622", font=(font, 9, "bold"), width=11, anchor="w"
        )
        self.mode_lbl = self.tk.Label(
            labels, text="DRY-RUN", fg="#94A3B8", bg="#111622", font=(font, 8, "bold"), anchor="w"
        )
        for label in (self.state_lbl, self.mode_lbl):
            label.pack(fill="x")
            label.bind("<ButtonPress-1>", self._on_drag_start)
            label.bind("<B1-Motion>", self._on_drag_move)

    def _http_base(self) -> str:
        base = self.ws_url.replace("wss://", "https://").replace("ws://", "http://")
        return base.split("/v1/")[0].rstrip("/")

    def _post_net(self, kind: str, payload: Any) -> bool:
        loop, out_queue = self.net_loop, self.out_queue
        if loop is None or out_queue is None or loop.is_closed():
            return False
        try:
            # Bind to this connection's queue, never to a future connection.
            loop.call_soon_threadsafe(out_queue.put_nowait, (kind, payload))
        except RuntimeError:
            return False
        return True

    def _on_submit_text(self, _event: Any = None) -> None:
        txt = self.entry.get().strip()
        if not txt:
            return
        if self._post_net("json", {"type": "input.text.append", "data": {"text": txt}}):
            self.entry.delete(0, "end")
        else:
            self._show_caption("Not sent: backend disconnected. Retry after reconnecting.")

    def _push_settings_to_backend(self, payload: dict[str, Any], device_target: str) -> tuple[bool, str]:
        http_base = self._http_base()
        try:
            _post_json(http_base, "/v1/config", payload, self._settings_opener)
            _post_json(http_base, "/v1/device", {"device_target": device_target}, self._settings_opener)
            return True, ""
        except Exception as exc:
            err_msg = f"Saved locally, but local runtime is offline ({http_base}): {exc}"
            print(f"{self._settings_log_prefix} {err_msg}", flush=True)
            self.ui_queue.put(("status", "Offline"))
            self.ui_queue.put(
                ("say", f"Saved locally — local runtime is offline ({http_base}).{self._offline_caption_suffix}")
            )
            return False, err_msg

    def _request_owned_backend_shutdown(self) -> bool:
        if not self.owns_backend:
            return False
        try:
            _post_json(
                self._http_base(),
                "/v1/shutdown",
                {"exclude_session": self.session_id},
                self._settings_opener,
                timeout=1.2,
            )
            return True
        except Exception as exc:
            if self._shutdown_notice_prefix:
                print(f"{self._shutdown_notice_prefix} Backend shutdown notice: {exc}", flush=True)
            return False

    def _hydrate_saved_settings_to_backend(self) -> None:
        warning, applied = hydrate_backend_settings(
            self._settings_path(),
            self._http_base(),
            fresh_backend=self.fresh_backend,
            target=self.launch_target,
            opener=self._settings_opener,
        )
        if applied:
            self.fresh_backend = False
        if warning:
            print(f"{self._settings_log_prefix} Startup hydrate warning: {warning}", flush=True)

    async def _handle_computer_command(self, item: dict[str, Any], frame: Any) -> dict[str, Any]:
        """Parse and run one native command, acknowledging rehearsal commands without side effects."""
        cmd_id = str(item.get("cmd_id") or "") if isinstance(item, dict) else ""
        started = time.perf_counter()

        def finish(ok: bool, error: str | None) -> dict[str, Any]:
            return {
                "cmd_id": cmd_id,
                "ok": ok,
                "error": error,
                "exec_ms": round((time.perf_counter() - started) * 1000.0, 1),
                "at": time.time(),
            }

        if not isinstance(item, dict):
            return finish(False, "invalid_computer_command")
        wire_norm = str(item.get("line") or "").strip()
        if wire_norm == 'done ""':
            return finish(True, None)
        if wire_norm.startswith("double "):
            wire_norm = "double_click " + wire_norm[7:]
        elif wire_norm.startswith("click ") and wire_norm.endswith(" right"):
            wire_norm = "right_click " + wire_norm[6:-6].strip()
        target = item.get("target")
        parsed = _parse_wire_action(wire_norm, target)
        if parsed is None:
            if item.get("mode") == "drive":
                return finish(False, "invalid_computer_command")
            return finish(True, None)

        if (
            isinstance(target, dict)
            and frame
            and frame.width > 0
            and frame.height > 0
            and self.screen_w > 0
            and self.screen_h > 0
        ):
            try:
                rx = int(float(target.get("x", 0)) / frame.width * self.screen_w)
                ry = int(float(target.get("y", 0)) / frame.height * self.screen_h)
            except (TypeError, ValueError, OverflowError):
                pass
            else:
                self.ui_queue.put(("cursor", (rx, ry, parsed.verb)))
                if self._ripple and parsed.verb in ("click", "double_click", "right_click", "drag"):
                    self.ui_queue.put(("ripple", (rx, ry)))

        if item.get("mode") != "drive":
            return finish(True, None)
        if not self.drive_enabled:
            error = "drive_not_negotiated" if self.drive_consent else "local_drive_consent_required"
            return finish(False, error)

        result = await self.executor.execute(parsed, frame)
        if not result.ok and result.error and self._uipi_hint and "Windows UIPI" in str(result.error):
            self.ui_queue.put(("say", self._uipi_hint))
        return finish(result.ok, result.error)
