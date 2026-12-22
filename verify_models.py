"""Only two synthetic cards. No OS input, screen access or user content."""

import asyncio
import json
import sys
import time
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent / "miniskydive" / "src"))
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.reflector import parse_reflection_json
from skydive_agent.config import load_config
from skydive_agent.llm.client import UnifiedDualModeLLM
from skydive_agent.llm.company_responses import MODELS, uses_bridge
from skydive_agent.types import ScreenFrame

APP = Path(__file__).resolve().parent / "miniskydive"


def bridge_config():
    cfg = load_config(APP / "config.toml").llm
    if not uses_bridge(cfg):
        raise RuntimeError("模型测试仅支持本机桥接服务")
    return cfg


async def test(model, i):
    cfg = bridge_config()
    cfg.model = model
    out = {"model": model}
    img = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(img)
    blocks = [(50, 30, 210, 130), (417, 200, 577, 300)]
    goal = blocks[i]
    for j, rect in enumerate(blocks):
        draw.rounded_rectangle(rect, radius=16, fill="blue" if i == j else "red")
    raw = BytesIO()
    img.save(raw, format="JPEG")
    frame = ScreenFrame(jpeg_bytes=raw.getvalue(), width=640, height=360, seq=1)
    messages = [
        {
            "role": "system",
            "content": "Read the screenshot as pixels and emit exactly one desktop action line: click X Y. Origin: top left. No explanations.",
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "640×360，点击蓝色按钮的中心。"},
                {"type": "image_url", "image_url": {"url": frame.data_url()}},
            ],
        },
    ]
    llm = UnifiedDualModeLLM(cfg)
    try:
        start = time.perf_counter()
        text = ""
        first_line = None
        async for chunk in llm.stream_fast_action(messages):
            text += chunk
            if first_line is None and "\n" in text:
                first_line = time.perf_counter()
        out["line_ms"] = round(((first_line or time.perf_counter()) - start) * 1000)
        out["ttft_ms"] = round(llm.last_ttft_ms or 0)
        cmd = parse_action_line(text.strip())
        if cmd and cmd.verb == "click":
            x, y = cmd.args["x"], cmd.args["y"]
            out["xy"] = [x, y]
            out["hit"] = goal[0] <= x <= goal[2] and goal[1] <= y <= goal[3]
        else:
            out["hit"] = False
        messages[0]["content"] = (
            "Verify the task. Reply as JSON only with keys task_completed (boolean), should_continue (boolean), next_action_plan (string)."
        )
        messages.extend(
            [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": "模拟点击结果：已成功点击蓝色按钮，任务已完成。请返回验证 JSON。",
                },
            ]
        )
        r = await llm.reflect_low_thinking(messages)
        check = parse_reflection_json(r.content)
        out["reflect_ms"] = round(r.elapsed_ms)
        out["reflect_ok"] = check.task_completed and not check.should_continue
    except Exception as e:
        out["error"] = type(e).__name__
    finally:
        await llm.aclose()
    print(out, flush=True)
    return out


async def main():
    results = await asyncio.gather(*(test(m, i) for i, m in enumerate(MODELS)))
    (APP.parent / "model-test.json").write_text(json.dumps(results, indent=2))
    assert all(r.get("hit") and r.get("reflect_ok") for r in results)


if __name__ == "__main__":
    asyncio.run(main())
