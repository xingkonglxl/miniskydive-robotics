"""Stream the two workstation models through the installed local Responses bridge."""

import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

BASE = "http://127.0.0.1:47181/v1"
MODELS = ("gpt-6.3-astra", "deepseek-v4-flash")
EFFORTS = {
    MODELS[0]: ("low", "medium", "high", "xhigh", "default"),
    MODELS[1]: ("low", "high", "max", "default"),
}


@dataclass
class SessionSpeed:
    """Client-local service preference and separate completed action/review receipts."""

    priority: bool = False
    receipts: dict[str, dict[str, str]] = field(default_factory=dict)


def _receipt(result, requested_tier):
    # Keep completed routing metadata only; never substitute the requested model.
    reasoning = result.get("reasoning")
    fields = {
        "response_model": result.get("model"),
        "response_service_tier": result.get("service_tier"),
        "response_effort": reasoning.get("effort") if isinstance(reasoning, dict) else None,
        "requested_service_tier": requested_tier,
    }
    return {k: v for k, v in fields.items()
            if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", v)}


def uses_bridge(cfg):
    return cfg.base_url.rstrip("/") == BASE


def _authorization():
    # Only the local bridge credential is needed. Company keys stay upstream.
    path = Path.home() / "Library/Application Support/ValenBridge/token"
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError()
            token = f.read(4096).decode("ascii").strip()
            if not token or not token.isprintable() or " " in token:
                raise ValueError()
        return "Bearer " + token
    except (OSError, ValueError):
        raise RuntimeError("本地模型桥接尚未就绪，请检查 ValenBridge。") from None


def _convert_part(part, *, omit: bool = False):
    kind = part["type"]
    if kind == "text":
        return {"type": "input_text", "text": part["text"]}
    if kind != "image_url":
        raise ValueError("公司模型仅支持文本和内嵌截图")
    image = part["image_url"]
    url = image["url"]
    if not url.startswith("data:image/"):
        raise ValueError("公司模型仅支持文本和内嵌截图")
    if omit:
        return None
    converted = {"type": "input_image", "image_url": url}
    if image.get("detail") == "low":
        converted["detail"] = "low"
    return converted


def convert(messages, *, image_limit=None):
    # Keep the current observation intact, including a motion sequence or
    # explicit recall. Limit older frames on the wire only, never in memory.
    keep = set()
    if image_limit:
        newest = True
        for i in range(len(messages)-1, -1, -1):
            parts = messages[i]["content"]
            if not isinstance(parts, list):
                continue
            for j in range(len(parts)-1, -1, -1):
                if parts[j]["type"] == "image_url" and (newest or len(keep) < image_limit):
                    keep.add((i, j))
            if keep:
                newest = False
            if len(keep) >= image_limit:
                break
    items = []
    for i, msg in enumerate(messages):
        content = msg["content"]
        if isinstance(content, list):
            parts = []
            for j, part in enumerate(content):
                omit = bool(image_limit) and (i, j) not in keep
                converted = _convert_part(part, omit=omit)
                if converted is None:
                    if not parts or parts[-1].get("text") != "[Older image omitted]":
                        parts.append({"type": "input_text", "text": "[Older image omitted]"})
                    continue
                parts.append(converted)
            content = parts
        items.append({"role": msg["role"], "content": content})
    return items


def _compact_fast_history(items):
    """Collapse only identical boilerplate in successive archived GUI turns.

    The wire objects here are fresh copies from convert(). A changed goal, plan,
    coordinate space, motion sequence, warning, or live utterance starts a new
    run. Keep the first prompt of each run and all observations with images.
    """
    previous = None
    for msg in items[:-1]:
        if msg["role"] == "assistant":
            continue
        parts = msg["content"]
        if (
            msg["role"] != "user"
            or not isinstance(parts, list)
            or len(parts) != 2
            or parts[0]["type"] != "input_text"
            or parts[1].get("text") != "[Older image omitted]"
        ):
            previous = None
            continue
        lines = parts[0]["text"].split("\n")
        if (
            len(lines) not in (7, 8)
            or lines[0] != "[MODE: FAST_ACTION]"
            or not lines[1].startswith("Timestamp: ")
            or not lines[2].startswith("Goal: ")
            or not lines[3].startswith(("Screenshot resolution: ", "Coordinates: "))
            or not lines[4].startswith("Step: ")
            or not lines[5].startswith("Previous action: ")
            or (len(lines) == 8 and not lines[6].startswith("Active plan from planner: "))
            or not lines[-1].startswith("Inspect the latest screenshot and stream updates. ")
        ):
            previous = None
            continue
        repeated = lines[2:4] + lines[6:]
        if repeated == previous:
            parts[0]["text"] = "\n".join(lines[:2] + lines[4:6])
        previous = repeated


def output_budget(cfg, *, reflect: bool = False) -> int:
    """Keep reasoning models enough headroom to emit their final action/JSON.

    Company DeepSeek spends hidden reasoning tokens against the same output
    budget even at low effort.  The workstation config's 768-token fast budget
    is fine for non-reasoning models, but truncates DeepSeek before its first
    action.  A ceiling does not add latency when the model finishes early.
    """
    effort = cfg.company_effort
    model = cfg.model
    if model == MODELS[1]:
        floor = 12288 if effort in ("high", "max") else 6144
    else:
        floor = 8192 if effort in ("high", "xhigh") else 4096
    base = cfg.reflect_max_tokens if reflect else cfg.action_max_tokens
    return max(base, floor)


async def stream(client, cfg, messages, usage, *, speed: SessionSpeed, reflect=False, prompt_cache_key=None):
    model = cfg.model
    if not uses_bridge(cfg) or model not in MODELS:
        raise ValueError("请选择公司 GPT 或公司 DeepSeek")
    effort = cfg.company_effort
    if effort not in EFFORTS[model]:
        raise ValueError(f"{model} 不支持此推理强度")
    limit = {"low": 3 if reflect else 2, "medium": 4, "high": 6}.get(effort)
    payload = {
        "input": convert(messages, image_limit=limit),
        "model": model,
        "stream": True,
        "store": False,
        "max_output_tokens": output_budget(cfg, reflect=reflect),
    }
    if model == MODELS[0] and speed.priority:
        payload["service_tier"] = "priority"
    if model == MODELS[0] and prompt_cache_key:
        payload["prompt_cache_key"] = prompt_cache_key
    if model == MODELS[0] and effort in ("low", "medium"):
        _compact_fast_history(payload["input"])
    if effort != "default":
        payload["reasoning"] = {"effort": effort}
    if reflect:
        payload["text"] = {"format": {"type": "json_object"}}
    phase = "review" if reflect else "action"
    speed.receipts.pop(phase, None)
    seen = False
    async with client.stream(
        "POST", BASE + "/responses", json=payload,
        headers={"Authorization": _authorization()}, follow_redirects=False,
    ) as response:
        if response.status_code != 200:
            raise RuntimeError(f"{model} 本地桥接 HTTP {response.status_code}")
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            text = line[5:].strip()
            if not text:
                continue
            if text == "[DONE]":
                if seen:
                    return
                break
            event = json.loads(text)
            kind = event.get("type")
            if kind == "response.output_text.delta" and event.get("delta"):
                seen = True
                yield event["delta"]
            elif kind == "response.completed":
                result = event.get("response") or {}
                raw = result.get("usage") or {}
                usage.update(raw)
                receipt = _receipt(result, payload.get("service_tier"))
                usage.update(receipt)
                speed.receipts[phase] = receipt
                usage["prompt_tokens"] = raw.get("input_tokens", 0)
                if isinstance(raw.get("input_tokens_details"), dict):
                    usage["prompt_tokens_details"] = raw["input_tokens_details"]
                usage["completion_tokens"] = raw.get("output_tokens", 0)
                if not seen:
                    for item in result.get("output", []):
                        for part in item.get("content", []):
                            if part.get("type") == "output_text" and part.get("text"):
                                seen = True
                                yield part["text"]
                if seen:
                    return
                break
            elif kind in {"error", "response.failed", "response.incomplete", "response.refusal.done"} or event.get("error"):
                failed = event.get("response") or {}
                info = failed.get("error") or event.get("error") or {}
                reason = (failed.get("incomplete_details") or {}).get("reason")
                if reason == "max_output_tokens" or (isinstance(info, dict) and info.get("code") == "max_output_tokens"):
                    raise RuntimeError(f"{model} 输出达到上限，已停止。请检查当前画面后继续。")
                raise RuntimeError(f"{model} 模型返回失败或输出未完成")
    raise RuntimeError(f"{model} 流式响应中断或无文本")
