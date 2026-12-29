# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
"""Unified OpenAI-compatible Vision LLM client supporting fast chat & low-thinking modes.

Supports two execution modes against the SAME deployed model & shared KV-cache prefix:
1. `stream_fast_action(messages)`:
   - Disables CoT/thinking (`enable_thinking=False`) for sub-second token streaming.
   - Streams content deltas immediately so actions execute line-by-line without waiting for full generation.
2. `reflect_low_thinking(messages)`:
   - Enables thinking at `low` effort (`enable_thinking=True`, `reasoning_effort="low"`).
   - Requests JSON output (`response_format={"type": "json_object"}`) to decide whether to continue and plan the next step.
"""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import aclosing, asynccontextmanager
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterator, Protocol
from urllib.parse import quote, urlsplit

import httpx

from ..config import LLMConfig, sanitize_api_token, sanitize_ascii_field
from . import responses_bridge
from .realtime_bridge import ensure_loopback_no_proxy, is_loopback_url


# Some GPT responses continue a complete pointer command with a copy of
# the user prompt. Never interpret that copy as additional commands. A literal
# prompt marker inside quoted text (say, type, labels, ...) must pass through.
_POINTER_ECHO = re.compile(
    r"^\s*((?:click \d+ \d+(?: left)?|drag \d+ \d+ \d+ \d+))\s+USER: \[MODE: FAST_ACTION\]"
)


def _unsupported_fields(payload: dict, body: str, disabled: set[str]) -> bool:
    message = body[:1000].lower()
    if not re.search(
        r"unsupported|not\s+(?:be\s+)?support|unknown|unrecognized|"
        r"not allowed|not permitted|extra_forbidden",
        message,
    ):
        return False
    optional = {"stream_options", "response_format", "reasoning_effort", "chat_template_kwargs"}
    rejected = {key for key in optional & payload.keys() if key in message}
    disabled.update(rejected)
    return bool(rejected)


def _with_rescue_instruction(messages: list[dict[str, Any]], instruction: str) -> list[dict[str, Any]]:
    """Keep strict chat templates alternating roles without changing the caller's history."""
    if not messages or messages[-1].get("role") != "user":
        return [*messages, {"role": "user", "content": instruction}]
    last = messages[-1]
    content = last.get("content")
    if isinstance(content, list):
        content = [*content, {"type": "text", "text": instruction}]
    elif isinstance(content, str) and content:
        content = f"{content}\n\n{instruction}"
    else:
        content = instruction
    return [*messages[:-1], {**last, "content": content}]


@dataclass
class LLMCallResult:
    content: str
    reasoning_content: str = ""
    elapsed_ms: float = 0.0
    ttft_ms: float | None = None
    usage: dict[str, Any] = field(default_factory=dict)


class DualModeLLM(Protocol):
    last_usage: dict[str, Any]
    last_ttft_ms: float | None

    def stream_fast_action(self, messages: list[dict[str, Any]]) -> AsyncIterator[str]: ...
    async def reflect_low_thinking(self, messages: list[dict[str, Any]]) -> LLMCallResult: ...
    async def aclose(self) -> None: ...


class UnifiedDualModeLLM:
    def __init__(
        self,
        cfg: LLMConfig,
        *,
        http_client: httpx.AsyncClient | None = None,
        session_id: str | None = None,
    ):
        self.cfg = cfg
        self.session_id: str = session_id or f"s_{uuid.uuid4().hex[:16]}"
        # Keep GPT actions and verification on one cache route. Do not send
        # a caller-supplied session name or share the key across child clients.
        self._prompt_cache_key = uuid.uuid4().hex
        # for_session shares cfg with the parent, so keep this opt-in on the client.
        self.bridge_speed = responses_bridge.SessionSpeed()
        ensure_loopback_no_proxy()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(cfg.timeout_s, connect=10.0),
        )
        self.last_usage: dict[str, Any] = {}
        self.last_ttft_ms: float | None = None
        self._dedup_checked: bool = False
        self._dedup_enabled: bool = False
        self._uploaded_img_keys: set[str] = set()

    def for_session(self, session_id: str) -> "UnifiedDualModeLLM":
        """Create a lightweight session-isolated client sharing the underlying HTTP pool."""
        child = UnifiedDualModeLLM(self.cfg, http_client=self._client, session_id=session_id)
        child._dedup_checked = self._dedup_checked
        child._dedup_enabled = self._dedup_enabled
        return child

    def _fallback_client(self) -> UnifiedDualModeLLM | None:
        """Retry just this request with independent credentials and image cache."""
        raw = sanitize_ascii_field(self.cfg.fallback_base_url)
        if not raw:
            return None
        try:
            parts = urlsplit(raw)
        except ValueError:
            return None
        url = parts._replace(path=parts.path.rstrip("/") or "/v1", fragment="").geturl()
        if url == self.cfg.base_url.rstrip("/"):
            return None
        key = sanitize_api_token(self.cfg.fallback_api_key_value)
        cfg = replace(
            self.cfg, base_url=url, model=self.cfg.fallback_model.strip() or self.cfg.model,
            api_key_value=key, api_key_cleared=not key, fallback_base_url="",
            fallback_model="", fallback_api_key_value="",
        )
        return UnifiedDualModeLLM(cfg, http_client=self._client, session_id=self.session_id)

    def _base_root(self) -> str:
        parts = urlsplit(sanitize_ascii_field(self.cfg.base_url))
        path = parts.path.rstrip("/").removesuffix("/v1")
        return parts._replace(path=path, query="", fragment="").geturl()

    async def _ensure_dedup_probe(self) -> bool:
        if self._dedup_checked:
            return self._dedup_enabled
        self._dedup_checked = True
        if not is_loopback_url(self.cfg.base_url):
            return False
        try:
            resp = await self._client.get(f"{self._base_root()}/_dedup_health", timeout=1.5)
            if resp.status_code == 200 and resp.json().get("image_dedup") is True:
                self._dedup_enabled = True
                print("[LLM] Image-dedup proxy detected (1x upload per frame)", flush=True)
        except Exception:
            self._dedup_enabled = False
        return self._dedup_enabled

    def _compress_images(self, messages: list[dict[str, Any]], *, force_upload_keys: set[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        """Replace previously uploaded base64 screenshots with `cache://<sha256>` references."""
        if not self._dedup_enabled:
            return messages, []
        force = force_upload_keys or set()
        newly_sent: list[str] = []
        out_msgs: list[dict[str, Any]] = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                out_msgs.append(msg)
                continue
            new_parts: list[Any] = []
            changed = False
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    iu = part.get("image_url")
                    url = iu.get("url") if isinstance(iu, dict) else None
                    if isinstance(url, str) and url.startswith("data:image/"):
                        key = hashlib.sha256(url.encode("ascii")).hexdigest()[:24]
                        changed = True
                        if key in self._uploaded_img_keys and key not in force:
                            new_parts.append({"type": "image_url", "image_url": {"url": f"cache://{key}"}})
                        else:
                            new_parts.append({"type": "image_url", "image_url": {"url": url, "cache_key": key}})
                            newly_sent.append(key)
                        continue
                new_parts.append(part)
            out_msgs.append({**msg, "content": new_parts} if changed else msg)
        return out_msgs, newly_sent

    def _is_opencode_endpoint(self) -> bool:
        u = (self.cfg.base_url or "").strip().lower()
        key = sanitize_api_token(self.cfg.api_key())
        return ("opencode.ai" in u) or key.startswith("oc_sk_")

    def _headers(self) -> dict[str, str]:
        safe_sid = sanitize_ascii_field(self.session_id) or "default"
        headers = {
            "Content-Type": "application/json",
            "X-SkyDive-Session-Id": safe_sid,
        }
        if key := sanitize_api_token(self.cfg.api_key()):
            headers["Authorization"] = f"Bearer {key}"
        if self._is_opencode_endpoint():
            headers["x-opencode-session"] = safe_sid if safe_sid.startswith("ses_") else f"ses_{safe_sid}"
        return headers

    def _endpoint(self, suffix: str = "chat/completions") -> str:
        parts = urlsplit(sanitize_ascii_field(self.cfg.base_url))
        path = parts.path.rstrip("/") + "/" + suffix
        return parts._replace(path=path, fragment="").geturl()

    def _is_deepseek_official(self) -> bool:
        try:
            return urlsplit(sanitize_ascii_field(self.cfg.base_url)).hostname == "api.deepseek.com"
        except ValueError:
            return False

    def _supports_template_kwargs(self) -> bool:
        dialect = (self.cfg.dialect or "").strip().lower()
        return dialect.startswith("vllm") or (
            dialect in ("deepseek", "qwen4") and is_loopback_url(self.cfg.base_url)
            and not self._is_opencode_endpoint()
        )

    def build_fast_action_payload(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self.cfg.action_max_tokens,
            "temperature": 0.1,
        }
        if self._is_deepseek_official():
            payload["thinking"] = {"type": "disabled"}
        elif self._supports_template_kwargs():
            template_kwargs: dict[str, Any] = {"enable_thinking": False}
            if self.cfg.dialect.lower() == "deepseek":
                template_kwargs["thinking_mode"] = "chat"
            payload["chat_template_kwargs"] = template_kwargs
        return payload

    def build_low_reflect_payload(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": False,
            "temperature": 0.2,
            "max_tokens": self.cfg.reflect_max_tokens,
            "response_format": {"type": "json_object"},
        }
        if self._is_deepseek_official():
            # DeepSeek ignores template kwargs and rejects empty reasoning_effort.
            effort = (self.cfg.reflect_reasoning_effort or "").strip().lower()
            if effort in ("none", "disabled"):
                payload["thinking"] = {"type": "disabled"}
            else:
                payload["thinking"] = {"type": "enabled"}
                if effort:
                    payload["reasoning_effort"] = effort
        elif self._supports_template_kwargs():
            template_kwargs: dict[str, Any] = {
                "enable_thinking": True,
                "reasoning_effort": self.cfg.reflect_reasoning_effort,
            }
            if self.cfg.dialect.lower() == "deepseek":
                template_kwargs["thinking_mode"] = "thinking"
            else:
                payload["reasoning_effort"] = self.cfg.reflect_reasoning_effort
            payload["chat_template_kwargs"] = template_kwargs
        elif self.cfg.dialect.lower() == "openai" and self.cfg.reflect_reasoning_effort:
            payload["reasoning_effort"] = self.cfg.reflect_reasoning_effort
        return payload

    @asynccontextmanager
    async def _chat_request(self, messages: list[dict[str, Any]], *, reflect: bool):
        """Retry only before handing the response to the action parser."""
        route = self
        force_keys = None
        disabled: set[str] = set()
        while True:
            await route._ensure_dedup_probe()
            wire, sent = route._compress_images(messages, force_upload_keys=force_keys)
            build = route.build_low_reflect_payload if reflect else route.build_fast_action_payload
            payload = build(wire)
            for key in disabled:
                payload.pop(key, None)
            started = False
            try:
                async with self._client.stream(
                    "POST", route._endpoint(), headers=route._headers(), json=payload
                ) as resp:
                    if resp.is_success:
                        if reflect:
                            await resp.aread()
                        route._uploaded_img_keys.update(sent)
                        started = True
                        yield resp, route, payload
                        return
                    await resp.aread()
                    if resp.status_code == 409 and route._dedup_enabled and force_keys is None:
                        try:
                            missing = set(resp.json().get("missing_keys") or [])
                        except (ValueError, AttributeError, TypeError):
                            missing = set()
                        force_keys = missing or set(route._uploaded_img_keys)
                        route._uploaded_img_keys.difference_update(force_keys)
                        continue
                    if resp.status_code == 400 and _unsupported_fields(payload, resp.text, disabled):
                        continue
                    if resp.status_code not in (502, 503, 504) or not (backup := route._fallback_client()):
                        raise RuntimeError(f"LLM HTTP {resp.status_code}")
            except (
                httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout,
                httpx.ReadError, httpx.ReadTimeout, httpx.RemoteProtocolError,
                httpx.WriteError,
            ) as exc:
                if started or not (backup := route._fallback_client()):
                    raise RuntimeError(f"LLM transport error: {type(exc).__name__}") from None
            route = backup
            disabled.clear()
            force_keys = None

    async def stream_fast_action(self, messages: list[dict[str, Any]]) -> AsyncIterator[str]:
        if responses_bridge.uses_bridge(self.cfg):
            self.last_usage = {}
            self.last_ttft_ms = None
            t0 = time.perf_counter()
            chunks = responses_bridge.stream(
                self._client, self.cfg, messages, self.last_usage, prompt_cache_key=self._prompt_cache_key,
                speed=self.bridge_speed,
            )
            guard = self.cfg.model == responses_bridge.GPT and self.cfg.bridge_effort == "low"
            pending = ""
            async with aclosing(chunks):
                async for text in chunks:
                    if self.last_ttft_ms is None:
                        self.last_ttft_ms = 1000 * (time.perf_counter() - t0)
                    if guard:
                        pending += text
                        match = _POINTER_ECHO.match(pending)
                        if match:
                            self.last_usage["echo_stopped"] = True
                            yield match[1] + "\n"
                            return
                        # Buffer only the first pointer line until its usual
                        # parser boundary. Stream everything else normally.
                        head = pending.lstrip()
                        if ("\n" not in head and len(head) < 128
                                and any(head.startswith(v) or v.startswith(head) for v in ("click ", "drag "))):
                            continue
                        text, pending, guard = pending, "", False
                    yield text
                if pending:
                    yield pending
            return
        self.last_usage = {}
        self.last_ttft_ms = None
        t0 = time.perf_counter()
        finished = False
        async with self._chat_request(messages, reflect=False) as (resp, _, _):
            async for line in resp.aiter_lines():
                if not line or line.startswith((":", "event:", "id:", "retry:")):
                    continue
                if not line.startswith("data:"):
                    raise RuntimeError("Fast action LLM invalid SSE field")
                text = line[5:].strip()
                if text == "[DONE]":
                    finished = True
                    break
                if not text:
                    continue
                try:
                    event = json.loads(text)
                except json.JSONDecodeError:
                    raise RuntimeError("Fast action LLM invalid SSE data") from None
                if not isinstance(event, dict) or event.get("error") is not None:
                    raise RuntimeError("Fast action LLM stream error")
                if isinstance(event.get("usage"), dict):
                    self.last_usage = event["usage"]
                choices = event.get("choices", [])
                if not isinstance(choices, list) or (choices and not isinstance(choices[0], dict)):
                    raise RuntimeError("Fast action LLM invalid SSE event")
                if not choices:
                    continue
                choice = choices[0]
                if reason := choice.get("finish_reason"):
                    if str(reason).lower() not in ("stop", "eos", "end_turn"):
                        raise RuntimeError("Fast action LLM stream incomplete")
                    finished = True
                delta = choice.get("delta") or {}
                if not isinstance(delta, dict):
                    raise RuntimeError("Fast action LLM invalid SSE delta")
                if content := delta.get("content"):
                    if self.last_ttft_ms is None:
                        self.last_ttft_ms = (time.perf_counter() - t0) * 1000.0
                    yield content
            if not finished:
                raise RuntimeError("Fast action LLM stream ended before completion")

    async def reflect_low_thinking(self, messages: list[dict[str, Any]]) -> LLMCallResult:
        if responses_bridge.uses_bridge(self.cfg):
            t0 = time.perf_counter()
            self.last_usage = {}
            chunks = [
                text async for text in responses_bridge.stream(
                    self._client, self.cfg, messages, self.last_usage, reflect=True,
                    prompt_cache_key=self._prompt_cache_key, speed=self.bridge_speed,
                )
            ]
            return LLMCallResult(content="".join(chunks).strip(), usage=self.last_usage,
                                 elapsed_ms=1000 * (time.perf_counter() - t0))
        t0 = time.perf_counter()
        async with self._chat_request(messages, reflect=True) as (resp, route, payload):
            data = resp.json()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        self.last_usage = usage
        choices = data.get("choices") or []
        msg = choices[0].get("message") if choices else {}
        content = (msg.get("content") or "").strip() if isinstance(msg, dict) else ""
        reasoning = (msg.get("reasoning_content") or msg.get("reasoning") or "").strip() if isinstance(msg, dict) else ""
        if not content:
            # Reasoning hit reflect_max_tokens inside <think>; rescue strict JSON immediately with thinking disabled.
            rescue_msgs = _with_rescue_instruction(
                payload["messages"],
                f"[Completed reasoning excerpt]\n{reasoning[-2000:]}\n\n"
                "Output ONLY the final valid JSON object with exact keys: "
                "task_completed, should_continue, next_action_plan.",
            )
            rescue_payload = route.build_fast_action_payload(rescue_msgs)
            rescue_payload["stream"] = False
            rescue_payload.pop("stream_options", None)
            rescue_payload["max_tokens"] = 512
            if "response_format" in payload:
                rescue_payload["response_format"] = payload["response_format"]
            if "chat_template_kwargs" not in payload:
                rescue_payload.pop("chat_template_kwargs", None)
            r2 = await self._client.post(route._endpoint(), headers=route._headers(), json=rescue_payload)
            if r2.status_code < 400:
                c2 = r2.json().get("choices") or []
                m2 = c2[0].get("message") if c2 else {}
                content = (m2.get("content") or "").strip() if isinstance(m2, dict) else ""
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return LLMCallResult(
            content=content,
            reasoning_content=reasoning,
            elapsed_ms=elapsed_ms,
            usage=usage,
        )

    async def prefill_cache(self, messages: list[dict[str, Any]]) -> float:
        """Request prefix reuse after a window rollover where the provider supports caching.

        Local DeepSeek servers with separate chat and thinking templates get one request per prefix.
        """
        import asyncio

        if responses_bridge.uses_bridge(self.cfg) or self._is_deepseek_official():
            return 0.0
        await self._ensure_dedup_probe()
        req_msgs = list(messages)
        if not req_msgs or req_msgs[-1].get("role") != "user":
            req_msgs.append({"role": "user", "content": "[PREFILL]"})
        req_msgs, newly_sent = self._compress_images(req_msgs)

        async def _send(payload: dict[str, Any]) -> None:
            resp = await self._client.post(self._endpoint(), headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"Prefill HTTP {resp.status_code}")

        fast_payload = self.build_fast_action_payload(req_msgs)
        fast_payload["stream"] = False
        fast_payload.pop("stream_options", None)
        fast_payload["max_tokens"] = 1

        t0 = time.perf_counter()
        if self.cfg.dialect.lower() == "deepseek" and self._supports_template_kwargs():
            slow_payload = self.build_low_reflect_payload(req_msgs)
            slow_payload.pop("response_format", None)
            slow_payload["max_tokens"] = 1
            await asyncio.gather(_send(fast_payload), _send(slow_payload))
        else:
            await _send(fast_payload)
        self._uploaded_img_keys.update(newly_sent)
        return (time.perf_counter() - t0) * 1000.0

    async def detect_max_model_len(self) -> int | None:
        """Query OpenAI-compatible `/v1/models` to read deployed server `max_model_len` (best-effort)."""
        if responses_bridge.uses_bridge(self.cfg):
            return None
        try:
            url = self._endpoint("models")
            resp = await self._client.get(url, headers=self._headers(), timeout=3.0)
            if resp.status_code >= 400:
                return None
            items = resp.json().get("data") or []
            for item in items:
                if isinstance(item, dict) and item.get("id") == self.cfg.model:
                    val = item.get("max_model_len")
                    if isinstance(val, int) and val > 0:
                        return val
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("max_model_len"), int):
                    return int(item["max_model_len"])
        except Exception:
            return None
        return None

    async def release_remote_session(self) -> None:
        """Best-effort cleanup of this session's image-dedup bucket on the remote proxy."""
        if not self._dedup_enabled or not self._uploaded_img_keys:
            return
        try:
            await self._client.delete(
                f"{self._base_root()}/_dedup_session/{quote(self.session_id, safe='')}",
                headers=self._headers(),
                timeout=2.0,
            )
        except Exception:
            pass
        finally:
            self._uploaded_img_keys.clear()

    async def aclose(self) -> None:
        await self.release_remote_session()
        if self._owns_client:
            await self._client.aclose()
