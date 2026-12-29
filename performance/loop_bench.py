#!/usr/bin/env python3
"""Comparable simulator benchmark for a selected MiniSkydive source tree.

The source root is selected before importing sim_bench so unchanged and edited
runtime/client trees can be measured under identical browser and model settings.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from statistics import median
from unittest.mock import patch

from report_utils import count_input_images


def case_parser(*, numeric=False):
    p = argparse.ArgumentParser(description="MiniSkydive simulator benchmark")
    p.add_argument("--code-root", type=Path, required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--model", help="Configured bridge model ID (defaults to GPT)")
    p.add_argument("--effort", default="low")
    controls = ("axis", "button", "numeric") if numeric else ("axis", "button")
    p.add_argument("--control", choices=controls, required=True)
    p.add_argument("--max-steps", type=int, default=28)
    p.add_argument("--max-seconds", type=float, default=180.0)
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(claude=False, dry_run=False, sim_prompt=False, mac_buttons=False)
    return p


def prepare_case(parser, args):
    """Import only the requested source tree, then check module cache hits too."""
    args.code_root = args.code_root.expanduser().resolve()
    args.out_dir = args.out_dir.expanduser().resolve()
    with patch.object(sys, "path", [str(args.code_root), *sys.path]):
        from skydive_agent.agent import runtime
        from skydive_agent.llm import client, responses_bridge
        import sim_bench as bench

    args.imports = {}
    for module in (runtime, client, responses_bridge):
        path = Path(module.__file__).resolve()
        if not path.is_relative_to(args.code_root):
            raise RuntimeError(f"wrong import: {path} not under {args.code_root}")
        args.imports[path.stem] = str(path)
    if args.model is None:
        args.model = responses_bridge.GPT
    bench.validate_args(parser, args)


def iso_epoch(value: str) -> float:
    from datetime import datetime

    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


async def run_measured(bench, args, **options):
    """Count converted images only during this isolated benchmark run."""
    counts = []
    bridge = bench.responses_bridge
    convert = bridge.convert

    def observe_images(*args, **kwargs):
        items = convert(*args, **kwargs)
        counts.append(count_input_images(items))
        return items

    with patch.object(bridge, "convert", observe_images):
        rc, result = await bench.run_case(
            args, viewport={"width": 1280, "height": 828}, **options
        )
    return {
        "label": args.label,
        "code_root": str(args.code_root),
        "imports": args.imports,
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
        "timing": diagnostics_timing(args.out_dir / "diagnostics.log"),
        "sent_images_per_call": counts,
    }, result.get("page_setup") or {}


def save_summary(out_dir, summary):
    (out_dir / "loop_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary["exit_code"]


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


def parse_args(argv=None) -> argparse.Namespace:
    parser = case_parser()
    parser.add_argument("--mac-buttons", action="store_true")
    args = parser.parse_args(argv)
    prepare_case(parser, args)
    return args


async def main(argv=None) -> int:
    args = parse_args(argv)
    import sim_bench as bench

    instructions = (
        "你操作的是机器人仿真网页，左图全景、右图腕部。仅用画面下方的控件。"
        "若为点按模式点击平移步长预设值，再点轴的加减号，可重复点同一按钮；"
        "若为拖拽模式在左下沿彩色轴线拖动。两种模式都可点击闭合、张开。"
        "每次看最新截图给出下一步。不能直接拖动物体或使用脚本，不要切换控制模式。"
        "按当前目标的文字与最新画面判断是否完成；是否保持夹持或松开退开也由目标决定。"
    )
    executor = bench.RestrictedWebExecutor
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

        executor = MacButtons

    summary, _ = await run_measured(
        bench, args, instructions=instructions, executor_factory=executor
    )
    return save_summary(args.out_dir, summary)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
