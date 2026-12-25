"""Cross-site request guard for the local brain API (HTTP + WebSocket).

The brain listens on 127.0.0.1 without a login, so every web page open in the user's browser can
reach it. Without this guard a malicious page could POST to `/v1/config` (e.g. point `llm.base_url`
at its own server, which then receives the API key and the screenshots) or open `/v1/session` and
submit instructions (cross-site request forgery / cross-site WebSocket hijacking), and a
DNS-rebinding page could even read the responses.

Browsers label such requests, so the guard rejects them before any route runs:
  * `Host` must be `localhost`, an IP literal, or listed in `[server] allowed_hosts` /
    `SKYDIVE_ALLOWED_HOSTS` (blocks DNS rebinding, whose requests carry the attacker's hostname).
  * `Origin`, when present, must be the brain's own origin (the built-in /console and /phone pages)
    or listed in `[server] allowed_origins` / `SKYDIVE_ALLOWED_ORIGINS`. `Origin: null` is refused.
  * `Sec-Fetch-Site` other than `same-origin` / `none` is refused, except for allowlisted origins
    and top-level GET navigations (a link to /console).

Native clients (macOS app, Windows/Linux companions, MCP server, curl, Python scripts) send no
`Origin` / `Sec-Fetch-*` headers and are not affected. Rejected HTTP requests get 403; rejected
WebSocket handshakes are closed before `accept`, which the server turns into HTTP 403.
"""

from __future__ import annotations

import ipaddress
import json
import os
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

from starlette.middleware.cors import CORSMiddleware

_DEFAULT_PORTS = {"http": 80, "https": 443}
_MAX_LOGGED = 50


def _allowlist(value: Iterable[str] | str, env: str) -> set[str]:
    """Combine TOML and comma-separated environment entries; require exact names."""
    entries = value.split(",") if isinstance(value, str) else value
    return {
        s.strip() for s in (*entries, *os.getenv(env, "").split(",")) if s.strip()
    } - {"*"}


def _split_host(value: str) -> tuple[str, int | None]:
    """'Host' header -> (lower-case hostname without brackets, port or None)."""
    value = value.strip().lower()
    if value.startswith("["):  # [::1]:8790
        end = value.find("]")
        if end < 0:
            return value, None
        host, rest = value[1:end], value[end + 1 :]
        port_s = rest[1:] if rest.startswith(":") else ""
    elif value.count(":") == 1:
        host, port_s = value.split(":", 1)
    else:  # plain hostname, or a bare IPv6 literal
        host, port_s = value, ""
    try:
        port = int(port_s) if port_s else None
    except ValueError:
        port = -1
    return host.rstrip("."), port


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        return True
    except ValueError:
        return False


def _norm_origin(origin: str) -> str | None:
    """Serialize an origin like a browser (lower-case host, omit default port)."""
    try:
        parts = urlsplit(origin.strip())
        scheme = (parts.scheme or "").lower()
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return None
    if scheme not in _DEFAULT_PORTS or not host:
        return None
    return _format_origin(scheme, host, port)


def _format_origin(scheme: str, host: str, port: int | None) -> str:
    """Canonicalize an HTTP(S) origin from already parsed components."""
    host_s = f"[{host}]" if ":" in host else host
    suffix = "" if port is None or port == _DEFAULT_PORTS[scheme] else f":{port}"
    return f"{scheme}://{host_s}{suffix}"


class LocalOriginGuard:
    """Pure ASGI middleware (works for both `http` and `websocket` scopes)."""

    def __init__(
        self,
        app: Any,
        *,
        allowed_hosts: Iterable[str] | str = (),
        allowed_origins: Iterable[str] | str = (),
    ) -> None:
        self.app = app
        hosts = _allowlist(allowed_hosts, "SKYDIVE_ALLOWED_HOSTS")
        self.allowed_hosts = {_split_host(h)[0] for h in hosts}
        origins = _allowlist(allowed_origins, "SKYDIVE_ALLOWED_ORIGINS")
        self.allowed_origins = {n for n in map(_norm_origin, origins) if n}
        # Check Host and Origin before CORS can answer an OPTIONS preflight.
        if self.allowed_origins:
            self.app = CORSMiddleware(
                app,
                allow_origins=sorted(self.allowed_origins),
                allow_methods=["*"],
                allow_headers=["*"],
            )
        self._logged = 0

    def check(self, scope: dict[str, Any]) -> str | None:
        """Return the reason to block, or None to let the request through."""
        headers: dict[str, str] = {}
        for k, v in scope.get("headers") or ():
            headers.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
        host_header = headers.get("host")
        host, port = _split_host(host_header) if host_header is not None else ("", None)
        if host_header is not None:
            trusted_host = (
                host == "localhost"
                or _is_ip_literal(host)
                or host in self.allowed_hosts
            )
            if not trusted_host or (port is not None and not 0 <= port <= 65535):
                return f"untrusted Host header {host_header!r} (possible DNS rebinding)"
        origin = headers.get("origin")
        origin_norm = _norm_origin(origin) if origin is not None else None
        trusted_origin = origin_norm in self.allowed_origins
        if origin is not None and not trusted_origin:
            scheme = scope.get("scheme", "http")
            http_scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
            same_origin = (
                origin_norm is not None
                and host
                and http_scheme in _DEFAULT_PORTS
                and origin_norm == _format_origin(http_scheme, host, port)
            )
            if not same_origin:
                return f"cross-origin request from {origin!r}"
        site = (headers.get("sec-fetch-site") or "").lower()
        if site and site not in ("same-origin", "none"):
            # e.g. <img src="http://127.0.0.1:8790/v1/device/screenshot.jpg"> on another site: no Origin
            # header, but the browser still says where the request comes from.
            navigation = (
                scope["type"] == "http"
                and scope.get("method") in ("GET", "HEAD")
                and headers.get("sec-fetch-mode") == "navigate"
            )
            if not (trusted_origin or navigation):
                return f"cross-site request (Sec-Fetch-Site: {site})"
        return None

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        reason = self.check(scope)
        if reason is None:
            await self.app(scope, receive, send)
            return
        self._log(scope, reason)
        if scope["type"] == "websocket":
            msg = await receive()
            if msg.get("type") == "websocket.connect":
                await send(
                    {"type": "websocket.close", "code": 1008, "reason": "forbidden"}
                )
            return
        body = json.dumps(
            {
                "error": "forbidden",
                "detail": f"Blocked by MiniSkydive local API guard: {reason}. "
                "Native clients are unaffected; to allow a trusted web page add its origin to "
                "[server] allowed_origins or SKYDIVE_ALLOWED_ORIGINS.",
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    def _log(self, scope: dict[str, Any], reason: str) -> None:
        if self._logged >= _MAX_LOGGED:
            return
        self._logged += 1
        kind = "WS" if scope["type"] == "websocket" else scope.get("method", "?")
        tail = (
            " (further blocked requests are not logged)"
            if self._logged == _MAX_LOGGED
            else ""
        )
        print(
            f"[MiniSkydive] Security: blocked {kind} {scope.get('path', '')}: {reason}{tail}",
            flush=True,
        )


def is_loopback_host(host: str) -> bool:
    host = host.strip().strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
