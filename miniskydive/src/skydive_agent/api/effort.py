"""Local preferences for the two company models. No API credentials here."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from ..llm.company_responses import EFFORTS, MODELS, uses_bridge

NAMES = dict(zip(MODELS, ("公司 GPT", "公司 DeepSeek")))
LABELS = {"low": "快速", "medium": "适中", "high": "高", "max": "最高", "xhigh": "最高", "default": "服务端默认"}


class EffortSettings:
    def __init__(self, cfg):
        self.path = Path(cfg.company_preferences_file).expanduser() if cfg.company_preferences_file else None
        self.values = {m: cfg.company_effort if cfg.company_effort in opts else "low" for m, opts in EFFORTS.items()}
        if self.path and self.path.is_file():
            try:
                saved = json.loads(self.path.read_text())
                if isinstance(saved, dict):
                    for model, choices in EFFORTS.items():
                        if saved.get(model) in choices:
                            self.values[model] = saved[model]
            except (ValueError, OSError):
                print("[MiniSkydive] 无法读取推理设置，使用初始档位。", flush=True)

    def apply(self, cfg):
        if uses_bridge(cfg) and cfg.model in self.values:
            cfg.company_effort = self.values[cfg.model]

    def status(self, cfg):
        return {
            "active_model": cfg.model if uses_bridge(cfg) and cfg.model in EFFORTS else None,
            "models": [{"id": m, "name": NAMES[m], "effort": self.values[m], "options": list(opts)}
                       for m, opts in EFFORTS.items()],
        }

    def save(self, model, effort):
        if not isinstance(model, str) or effort not in EFFORTS.get(model, ()):
            raise ValueError("此模型不支持该推理强度")
        updated = {**self.values, model: effort}
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as f:
                tmp = Path(f.name)
            try:
                tmp.write_text(json.dumps(updated, indent=2) + "\n")
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
        self.values = updated

    def command(self, text, cfg, save):
        parts = text.strip().lower().split()
        if not parts:
            return None
        aliases = {"/low": "low", "/fast": "low", "/medium": "medium", "/high": "high",
                   "/max": "max", "/xhigh": "xhigh", "/default": "default"}
        if parts[0] not in (*aliases, "/think", "/effort"):
            return None
        model = cfg.model
        if not uses_bridge(cfg) or model not in self.values:
            return "请先在钥匙面板选择公司 GPT 或公司 DeepSeek。"
        tips = "/fast 快速 · " + ("/medium 适中 · " if model == MODELS[0] else "") + "/high 高 · /max 最高 · /default 默认"
        choice = aliases.get(parts[0])
        if choice is None and len(parts) == 2:
            choice = aliases.get("/" + parts[1])
        elif len(parts) != 1:
            choice = None
        if choice in ("max", "xhigh"):
            choice = "max" if model == MODELS[1] else "xhigh"
        if not choice:
            return f"{NAMES[model]} · 当前：{LABELS[self.values[model]]}。请单独发送 {tips}"
        if choice not in EFFORTS[model]:
            return f"{NAMES[model]} 可选：{tips}"
        try:
            save(model, choice)
        except OSError:
            return "推理设置未能保存，原设置仍然有效。"
        return f"{NAMES[model]} · 已设为{LABELS[choice]}（{choice}），下次模型请求生效。"
