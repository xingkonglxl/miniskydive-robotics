r"""Check Claude Code vision with a supplied simulator frame, after access is approved.

Example (in performance/):
  python -B claude_vision_check.py --frame tcp-runs/xyz-group/initial.jpg \
    --expected-x 447.94 --out-dir claude-runs/check-1

Requests are sequential: stop on a CLI or gateway failure. Results never
overwrite earlier evidence. The expected coordinate is not sent to Claude.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from claude_cli_bench import stream_cli


def read_image(path):
    from PIL import Image

    data = path.read_bytes()
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
        media_type = Image.MIME[image.format]
        image.verify()
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64.b64encode(data).decode("ascii"),
        },
    }


async def probe(model, level, kind, frame, expected_x):
    text_only = kind == "text"
    system = None if kind == "default" else "只根据提供的信息回答。"
    question = (
        "只回答 11+9 的计算结果"
        if text_only
        else "只返回这张机械臂仿真图下方「基座坐标」中 X 的数值（毫米，保留图中小数）。"
    )
    parts = [{"type": "text", "text": question}]
    if not text_only:
        parts.append(frame)
    row = dict(model=f"claude-{model}-5-6", effort=level, fast_requested=True)
    try:
        answer = "".join([s async for s in stream_cli(row, system, parts, timeout=12)])
        expected = 20 if text_only else expected_x
        try:
            row["read_correctly"] = Decimal(answer.strip()) == expected
        except InvalidOperation:
            row["read_correctly"] = False
    except TimeoutError:
        row["timeout"] = True
    except (RuntimeError, OSError, ValueError) as exc:
        row["failure"] = type(exc).__name__
    return dict(
        model=model,
        effort=level,
        input=kind,
        init_fast=row.get("init_fast"),
        fast=row["fast_mode_state"],
        speed=row["speed"],
        returned=row.get("returned_models", []),
        fast_requested=row["fast_requested"],
        error=not row["ok"],
        elapsed_s=row["elapsed_ms"] / 1000,
        **{
            k: row[k]
            for k in ("http", "read_correctly", "failure", "timeout")
            if k in row
        },
    )


async def run(frame, expected_x, output):
    models = ("opus", "sonnet")
    jobs = [(m, e, "screenshot") for e in ("low", "medium", "high") for m in models]
    jobs.extend((m, "low", kind) for m in models for kind in ("default", "text"))
    rows = []
    for model, level, kind in jobs:
        row = await probe(model, level, kind, frame, expected_x)
        rows.append(row)
        print(json.dumps(row), flush=True)
        if row["error"]:
            break
    output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return 0 if all(r.get("read_correctly") for r in rows) else 1


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--frame", type=Path, required=True, help="Simulator JPEG or PNG to send"
    )
    parser.add_argument(
        "--expected-x", default="447.94", help="Expected X in mm (default: 447.94)"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="New directory for claude-vision-results.json",
    )
    args = parser.parse_args()
    try:
        expected_x = Decimal(args.expected_x)
    except InvalidOperation:
        parser.error("expected X must be a number")
    if not expected_x.is_finite():
        parser.error("expected X must be finite")
    try:
        frame = read_image(args.frame)
        args.out_dir.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return asyncio.run(
        run(frame, expected_x, args.out_dir / "claude-vision-results.json")
    )


if __name__ == "__main__":
    raise SystemExit(main())
