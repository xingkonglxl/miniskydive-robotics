"""Run an independent series of simulator trials per model through loop_bench."""

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "miniskydive" / "src"


def lane(args):
    sys.path.insert(0, str(SRC))
    from skydive_agent.llm.responses_bridge import DEEPSEEK, GPT

    short, model = ("gpt", GPT) if args.lane == 0 else ("ds", DEEPSEEK)
    folder = "macmap" if args.mac_buttons else "retry" if args.mode else "matrix"
    failures = 0
    for effort, mode in [
        ("low", "button"),
        ("low", "axis"),
        ("high", "axis"),
        ("high", "button"),
    ]:
        if (args.mode and args.mode != mode) or (args.effort and args.effort != effort):
            continue
        label = f"{short}-{effort}-{mode}"
        out = HERE / folder / label
        if (out / "case.json").exists():
            continue
        print("starting", out, flush=True)
        cmd = [
            sys.executable,
            str(HERE / "loop_bench.py"),
            "--code-root",
            str(SRC),
            "--label",
            label,
            "--control",
            mode,
            "--model",
            model,
            "--effort",
            effort,
            "--out-dir",
            str(out),
        ]
        if args.mac_buttons:
            cmd.append("--mac-buttons")
        proc = subprocess.run(cmd)
        failures += proc.returncode != 0
        print("finished", out, proc.returncode, flush=True)
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lane", type=int, choices=(0, 1), help="0: GPT, 1: DeepSeek")
    parser.add_argument("mode", nargs="?", choices=("axis", "button"))
    parser.add_argument("effort", nargs="?", choices=("low", "high"))
    parser.add_argument("--mac-buttons", action="store_true")
    raise SystemExit(lane(parser.parse_args()))
