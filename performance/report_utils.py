"""Shared helpers for the offline benchmark report generators."""

from __future__ import annotations

import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


def read_json(path: Path) -> Any:
    """Read a UTF-8 JSON document from ``path``."""
    return json.loads(path.read_text(encoding="utf-8"))


def median_or_none(values: Iterable[float | None]) -> float | None:
    """Return the median of a non-empty sequence, or ``None`` when it is empty."""
    items = [v for v in values if v is not None]
    return statistics.median(items) if items else None


def script_json(value: Any) -> str:
    """Serialize JSON for safe embedding inside an inline ``<script>`` element."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def capture_lag_ms_by_step(
    events: Iterable[dict[str, Any]],
    *,
    allowed_verbs: set[str] | None = None,
) -> dict[int, float]:
    """Pair each step's last action receipt with its ``after_step_N`` frame.

    By default all action-result verbs except ``done`` are considered.  Pass
    ``allowed_verbs`` to restrict the calculation to specific action types.
    The interval includes simulator settling and frame archiving.
    """
    last_action: dict[int, datetime] = {}
    captures: dict[int, datetime] = {}
    for event in events:
        data = event.get("data") or {}
        try:
            timestamp = datetime.fromisoformat(str(event.get("ts")))
        except (TypeError, ValueError):
            continue
        if event.get("type") == "action.result":
            verb = data.get("verb")
            step = data.get("step")
            if step is None or (allowed_verbs is not None and verb not in allowed_verbs):
                continue
            if allowed_verbs is None and verb == "done":
                continue
            last_action[int(step)] = timestamp
        elif event.get("type") == "frame.captured":
            label = str(data.get("label") or "")
            if not label.startswith("after_step_"):
                continue
            try:
                step = int(label.rsplit("_", 1)[-1])
            except ValueError:
                continue
            captures[step] = timestamp

    lags: dict[int, float] = {}
    for step, captured in captures.items():
        action_ts = last_action.get(step)
        if action_ts is None:
            continue
        delta_ms = (captured - action_ts).total_seconds() * 1000.0
        if delta_ms >= 0:
            lags[step] = delta_ms
    return lags
