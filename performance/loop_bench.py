#!/usr/bin/env python3
"""Comparable simulator benchmark for a selected MiniSkydive source tree.

The source root is selected before importing sim_bench so unchanged and edited
runtime/client trees can be measured under identical browser and model settings.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--code-root", type=Path, required=True)
    p.add_argument("--label", required=True)
    p.add_argument(
        "--model",
        choices=("gpt-6.3-astra", "deepseek-v4-flash"),
        default="gpt-6.3-astra",
    )
    p.add_argument("--effort", default="low")
    p.add_argument("--control", choices=("axis", "button"), required=True)
    p.add_argument("--max-steps", type=int, default=28)
    p.add_argument("--max-seconds", type=float, default=180.0)
    p.add_argument("--mac-buttons", action="store_true")
    p.add_argument("--out-dir", type=Path, required=True)
    return p.parse_args()


def iso_epoch(value: str) -> float:
    from datetime import datetime

    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def observe_sent_images(company_responses):
    """Count image parts on each converted request without changing its contents."""
    counts = []
    convert = company_responses.convert

    def observe_images(*args, **kwargs):
        items = convert(*args, **kwargs)
        counts.append(
            sum(
                part.get("type") == "input_image"
                for item in items
                if isinstance(item.get("content"), list)
                for part in item["content"]
            )
        )
        return items

    company_responses.convert = observe_images
    return counts


def diagnostics_timing(path: Path) -> dict:
    if not path.exists():
        return {}
    rows = [
        json.loads(x)
        for x in path.read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    # A single model decision may dispatch several actions before one frame is
    # captured. Measure from the last state-changing/completion action only.
    latest_by_step: dict[int, dict] = {}
    for row in rows:
        data = row.get("data") or {}
        if (
            row.get("kind") == "runtime_event"
            and row.get("type") == "action.result"
            and isinstance(data.get("step"), int)
            and data.get("verb") not in ("done", "noop", "say")
        ):
            latest_by_step[data["step"]] = row
    frames = {r["seq"]: r for r in rows if r.get("kind") == "model_frame"}
    saved = {
        r["data"]["label"]: r
        for r in rows
        if r.get("kind") == "runtime_event" and r.get("type") == "frame.captured"
    }
    llm_fast = [r for r in rows if r.get("kind") == "fast_llm_call"]
    llm_reflect = [r for r in rows if r.get("kind") == "reflection_llm_call"]
    waits = []
    captures = []
    for ar in latest_by_step.values():
        t = iso_epoch(ar["ts"])
        f = saved.get(f"after_step_{ar['data']['step']}")
        if f and f["data"]["seq"] in frames:
            captures.append((iso_epoch(f["ts"]) - t) * 1000.0)
            waits.append((frames[f["data"]["seq"]]["ts"] - t) * 1000.0)

    def summarize(xs):
        return (
            {
                "n": len(xs),
                "median_ms": round(median(xs), 1),
                "sum_ms": round(sum(xs), 1),
            }
            if xs
            else {"n": 0, "median_ms": None, "sum_ms": 0.0}
        )

    return {
        "fast_call_elapsed_ms": summarize(
            [
                float(x["elapsed_ms"])
                for x in llm_fast
                if x.get("elapsed_ms") is not None
            ]
        ),
        "fast_provider_ttft_ms": summarize(
            [
                float(x["provider_ttft_ms"])
                for x in llm_fast
                if x.get("provider_ttft_ms") is not None
            ]
        ),
        "reflection_elapsed_ms": summarize(
            [
                float(x["elapsed_ms"])
                for x in llm_reflect
                if x.get("elapsed_ms") is not None
            ]
        ),
        "post_action_to_frame_log_ms": summarize(captures),
        "post_action_to_frame_ts_ms": summarize(waits),
    }


async def main() -> int:
    args = parse_args()
    code_root = args.code_root.expanduser().resolve()
    out_dir = args.out_dir.expanduser().resolve()
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.path.insert(0, str(code_root))
    import skydive_agent.agent.runtime as runtime_mod
    import skydive_agent.llm.client as client_mod

    if not Path(runtime_mod.__file__).resolve().is_relative_to(code_root):
        raise RuntimeError(
            f"wrong runtime import: {runtime_mod.__file__} not under {code_root}"
        )

    sys.path.insert(0, str(HERE))
    import sim_bench as bench
    from skydive_agent.llm import company_responses

    if not Path(company_responses.__file__).resolve().is_relative_to(code_root):
        raise RuntimeError(
            "wrong company_responses import: "
            f"{company_responses.__file__} not under {code_root}"
        )

    wire_counts = observe_sent_images(company_responses)
    bench.VIEWPORT.update(width=1280, height=828)
    instructions = (
        "你操作的是机器人仿真网页，左图全景、右图腕部。仅用画面下方的控件。"
        "若为点按模式点击平移步长预设值，再点轴的加减号，可重复点同一按钮；"
        "若为拖拽模式在左下沿彩色轴线拖动。两种模式都可点击闭合、张开。"
        "每次看最新截图给出下一步。不能直接拖动物体或使用脚本，不要切换控制模式。"
        "松爪确认碗已稳定在白盘上才算完成。"
    )
    if args.mac_buttons:

        class MacButtons(bench.RestrictedWebExecutor):
            async def execute(self, cmd, frame):
                if cmd.verb == "click" and cmd.args.get("button", "left") not in (
                    "left",
                    "right",
                    "middle",
                ):
                    cmd = bench.ActionCommand(
                        verb="click", args={**cmd.args, "button": "left"}, raw=cmd.raw
                    )
                return await super().execute(cmd, frame)

        bench.RestrictedWebExecutor = MacButtons

    bargs = bench.parse_args(
        [
            "--model",
            args.model,
            "--effort",
            args.effort,
            "--control",
            args.control,
            "--max-steps",
            str(args.max_steps),
            "--max-seconds",
            str(args.max_seconds),
            "--out-dir",
            str(out_dir),
        ]
    )
    rc, result = await bench.run_case(bargs, instructions=instructions)
    timing = diagnostics_timing(out_dir / "diagnostics.log")
    summary = {
        "label": args.label,
        "code_root": str(code_root),
        "imports": {
            "runtime": str(Path(runtime_mod.__file__).resolve()),
            "client": str(Path(client_mod.__file__).resolve()),
            "company_responses": str(Path(company_responses.__file__).resolve()),
        },
        "model": args.model,
        "effort": args.effort,
        "control": args.control,
        "mac_buttons": args.mac_buttons,
        "exit_code": rc,
        "duration_s": result.get("duration_s"),
        "status": (result.get("runtime_result") or {}).get("status"),
        "metrics": result.get("metrics") or {},
        "final_state": result.get("final_state") or {},
        "model_reported_done": result.get("model_reported_done"),
        "timing": timing,
        "sent_images_per_call": wire_counts,
    }
    (out_dir / "loop_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
