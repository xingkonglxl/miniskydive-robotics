"""Only two synthetic cards. No OS input, screen access or user content."""

import asyncio
import json
import re
import sys
import time
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent / "miniskydive" / "src"))
from skydive_agent.agent.reflector import parse_reflection_json
from skydive_agent.config import load_config
from skydive_agent.llm.client import UnifiedDualModeLLM
from skydive_agent.llm.responses_bridge import (
    DEEPSEEK,
    DEEPSEEK_RECEIPT,
    MODELS,
    require_bridge,
)
from skydive_agent.types import ScreenFrame

APP = Path(__file__).resolve().parent / "miniskydive"


def bridge_config():
    cfg = load_config(APP / "config.toml").llm
    cfg.base_url = require_bridge()
    return cfg


def receipt_model(receipt, requested):
    actual = (receipt or {}).get("response_model")
    if not actual:
        return None
    return actual == requested or (requested == DEEPSEEK and actual == DEEPSEEK_RECEIPT)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def ensure_success(results):
    require(bool(results), "未产生模型验证结果")
    failed = [
        str(r.get("model") or i + 1)
        for i, r in enumerate(results)
        if not (r.get("hit") and r.get("reflect_ok") and r.get("model_verified"))
    ]
    require(
        not failed,
        f"点击或复核失败，或两阶段模型回执未通过验证：{', '.join(failed)}",
    )


def image_part(img):
    raw = BytesIO()
    img.save(raw, format="JPEG")
    frame = ScreenFrame(raw.getvalue(), img.width, img.height)
    return {"type": "image_url", "image_url": {"url": frame.data_url()}}


async def test(model, i):
    cfg = bridge_config()
    cfg.model = model
    out = {
        "model": model,
        "model_verified": False,
        "receipt_status": "unverified",
        "receipts": {},
        "hit": False,
    }
    img = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(img)
    blocks = [(50, 30, 210, 130), (417, 200, 577, 300)]
    target = i % len(blocks)
    for j, rect in enumerate(blocks):
        draw.rounded_rectangle(rect, radius=16, fill="blue" if target == j else "red")
    messages = [
        {
            "role": "system",
            "content": "Read the screenshot as pixels and emit exactly one desktop action line: click X Y. Origin: top left. No explanations.",
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "640×360，点击蓝色按钮的中心。"},
                image_part(img),
            ],
        },
    ]
    llm = None
    try:
        llm = UnifiedDualModeLLM(cfg)
        start = time.perf_counter()
        text = ""
        first_line = None
        async for chunk in llm.stream_fast_action(messages):
            text += chunk
            if first_line is None and "\n" in text:
                first_line = time.perf_counter()
        out["line_ms"] = round(((first_line or time.perf_counter()) - start) * 1000)
        out["ttft_ms"] = round(llm.last_ttft_ms or 0)
        out["response"] = text
        click = re.fullmatch(r"click[ \t]+([0-9]+)[ \t]+([0-9]+)(?:\r?\n)?", text)
        if click:
            x, y = map(int, click.groups())
            out["xy"] = [x, y]
            if x < img.width and y < img.height:
                out["hit"] = img.getpixel((x, y)) == (0, 0, 255)
                draw.ellipse(
                    (x - 8, y - 8, x + 8, y + 8), fill="black", outline="white", width=2
                )
        messages[0]["content"] = (
            "Verify the task from the before and after screenshots. Reply as JSON only with keys "
            "task_completed (boolean), should_continue (boolean), next_action_plan (string)."
        )
        messages.extend(
            [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "这是操作后的截图，请根据画面判断任务是否完成。",
                        },
                        image_part(img),
                    ],
                },
            ]
        )
        r = await llm.reflect_low_thinking(messages)
        check = parse_reflection_json(r.content)
        out["reflect_ms"] = round(r.elapsed_ms)
        hit = out["hit"]
        out["reflect_ok"] = check.task_completed == hit and check.should_continue == (
            not hit
        )
    except Exception as e:
        out["error"] = type(e).__name__
    finally:
        if llm is not None:
            await llm.aclose()
            out["receipts"] = llm.bridge_speed.receipts
            checks = [
                receipt_model(out["receipts"].get(phase), model)
                for phase in ("action", "review")
            ]
            out["model_verified"] = all(check is True for check in checks)
            if any(check is False for check in checks):
                out["receipt_status"] = "mismatch"
            elif out["model_verified"]:
                out["receipt_status"] = "verified"
    print(out, flush=True)
    return out


async def main():
    results = await asyncio.gather(*(test(m, i) for i, m in enumerate(MODELS)))
    (APP.parent / "model-test.json").write_text(json.dumps(results, indent=2))
    ensure_success(results)


if __name__ == "__main__":
    asyncio.run(main())
