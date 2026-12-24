"""Local preferences for local bridge models. No API credentials here."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from ..llm.responses_bridge import (
    BASE,
    DEEPSEEK,
    EFFORTS,
    FAMILIES,
    GPT,
    SessionSpeed,
    uses_bridge,
)

LABELS = {
    "low": "快速",
    "medium": "适中",
    "high": "高",
    "max": "最高",
    "xhigh": "最高",
    "default": "服务端默认",
}
ALIASES = {
    "/low": "low",
    "/fast": "low",
    "/medium": "medium",
    "/high": "high",
    "/max": "max",
    "/xhigh": "xhigh",
    "/default": "default",
}


def model_command(text: str) -> list[str]:
    parts = text.lower().split()
    if parts and parts[0] in (
        *ALIASES,
        "/think",
        "/effort",
        "/speed",
        "/deep",
        "/ultrafast",
    ):
        return parts
    return []


def _speed_command(parts, model, speed: SessionSpeed | None):
    if model != GPT or speed is None:
        return "服务档只适用于本地桥接的 GPT 会话。"
    if parts == ["/speed", "fast"]:
        speed.priority = True
        return "本连接后续 GPT 请求将指定 priority，可能增加用量。完成后发 /speed 查桥接回执。"
    if parts == ["/speed", "default"]:
        speed.priority = False
        return "本连接后续 GPT 请求将不指定服务档。"
    current = "priority" if speed.priority else "不指定"
    lines = [f"下次 GPT 服务档请求：{current}。"]
    for key, label in (("action", "动作"), ("review", "复核")):
        receipt = speed.receipts.get(key)
        if not receipt:
            lines.append(f"最近{label}：未确认。")
            continue
        lines.append(
            f"最近{label}：{receipt.get('response_model', '未知模型')} · "
            f"服务档 {receipt.get('response_service_tier', '未确认')} "
            f"（请求：{receipt.get('requested_service_tier', '不指定')}）。"
        )
    lines.append("发送 /speed fast 请求优先档，/speed default 恢复默认。")
    return " ".join(lines)


class EffortSettings:
    def __init__(self, cfg):
        self.path = (
            Path(cfg.bridge_preferences_file).expanduser()
            if cfg.bridge_preferences_file
            else None
        )
        self.values = {
            m: cfg.bridge_effort if cfg.bridge_effort in opts else "low"
            for m, opts in EFFORTS.items()
        }
        if self.path and self.path.is_file():
            try:
                saved = json.loads(self.path.read_text())
                if isinstance(saved, dict):
                    self.values.update(
                        {
                            model: saved[model]
                            for model, choices in EFFORTS.items()
                            if saved.get(model) in choices
                        }
                    )
            except (ValueError, OSError):
                print("[MiniSkydive] 无法读取推理设置，使用初始档位。", flush=True)

    def apply(self, cfg):
        if uses_bridge(cfg) and cfg.model in self.values:
            cfg.bridge_effort = self.values[cfg.model]

    def status(self, cfg):
        return {
            "active_model": cfg.model
            if uses_bridge(cfg) and cfg.model in EFFORTS
            else None,
            "models": [
                {
                    "id": m,
                    "name": FAMILIES[m],
                    "effort": self.values[m],
                    "options": list(opts),
                }
                for m, opts in EFFORTS.items()
            ]
            if BASE
            else [],
        }

    def save(self, model, effort):
        if (
            not BASE
            or not isinstance(model, str)
            or effort not in EFFORTS.get(model, ())
        ):
            raise ValueError("此模型不支持该推理强度")
        updated = {**self.values, model: effort}
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.path.parent, delete=False
            ) as f:
                tmp = Path(f.name)
            try:
                tmp.write_text(json.dumps(updated, indent=2) + "\n")
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
        self.values = updated

    def command(self, text, cfg, save, speed):
        parts = model_command(text)
        if not parts:
            return None
        if parts[0] == "/deep":
            return "MiniSkydive 不切换本机全局模型分流。发送 /speed 可查看 GPT 动作和复核回执。"
        if parts[0] == "/ultrafast":
            return (
                "当前 MiniSkydive 模型不提供 Ultrafast。发送 /speed 可查看 GPT 服务档。"
            )
        model = cfg.model
        if not uses_bridge(cfg) or model not in self.values:
            return "请先在钥匙面板选择桥接的 GPT 或 DeepSeek。"
        if parts[0] == "/speed":
            return _speed_command(parts, model, speed)
        tips = (
            "/fast 低推理 · "
            + ("/medium 适中 · " if model == GPT else "")
            + "/high 高 · /max 最高 · /default 默认"
        )
        if model == GPT:
            tips += " · /speed 服务档"
        if len(parts) == 2 and parts[0] in ("/think", "/effort"):
            choice = ALIASES.get("/" + parts[1])
        elif len(parts) == 1:
            choice = ALIASES.get(parts[0])
        else:
            choice = None
        if choice in ("max", "xhigh"):
            choice = "max" if model == DEEPSEEK else "xhigh"
        if not choice:
            return f"{FAMILIES[model]} · 当前：{LABELS[self.values[model]]}。请单独发送 {tips}"
        if choice not in EFFORTS[model]:
            return f"{FAMILIES[model]} 可选：{tips}"
        try:
            save(model, choice)
        except OSError:
            return "推理设置未能保存，原设置仍然有效。"
        reply = f"{FAMILIES[model]} · 已设为{LABELS[choice]}（{choice}），下次模型请求生效。"
        if choice == "low":
            reply += "只调整推理强度，不改变服务档。"
        return reply
