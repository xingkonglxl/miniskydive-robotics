"""Check all exposed model/effort combinations against generated cards only."""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_installed import PERF, card_message, hit
from verify_models import bridge_config

from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.prompts import system_prompt
from skydive_agent.llm.client import UnifiedDualModeLLM
from skydive_agent.llm.responses_bridge import EFFORTS, FAMILIES
from skydive_agent.types import ReflectionDecision


async def sample(llm, side):
    row = {
        "model": FAMILIES[llm.cfg.model],
        "effort": llm.cfg.bridge_effort,
        "hit": False,
        "json": False,
    }
    start = time.perf_counter()
    try:
        m = [
            {"role": "system", "content": system_prompt(False)},
            card_message(
                side,
                "[MODE: FAST_ACTION]\nUser request: 点击蓝色按钮。Screenshot 800x480 pixels, output a single line click X Y at its center.",
            ),
        ]
        out = "".join([s async for s in llm.stream_fast_action(m)])
        row["ttft_ms"] = round(llm.last_ttft_ms or 0)
        action = parse_action_line(out.strip().splitlines()[0])
        if action and action.verb == "click":
            row["hit"] = hit(side, action.args["x"], action.args["y"])
        m = [
            card_message(
                side,
                'The screenshot follows a click. Return JSON only. If SUCCESS is shown output {"task_completed":true,"should_continue":false,"next_action_plan":""}; otherwise mark not completed.',
                after=True,
            )
        ]
        report = await llm.reflect_low_thinking(m)
        d = ReflectionDecision.model_validate_json(report.content)
        row["json"] = d.task_completed and not d.should_continue
    except Exception as e:
        row["err"] = type(e).__name__
    row["wall_s"] = round(time.perf_counter() - start, 3)
    return row


async def run():
    result = []
    cfg = bridge_config()
    llm = UnifiedDualModeLLM(cfg)
    try:
        for model, choices in EFFORTS.items():
            cfg.model = model
            for cfg.bridge_effort in choices:
                result.append(await sample(llm, len(result) % 2))
                (PERF / "levels.json").write_text(json.dumps(result, indent=2))
                print(result[-1], flush=True)
    finally:
        await llm.aclose()
    assert all(r["hit"] and r["json"] for r in result)


if __name__ == "__main__":
    asyncio.run(run())
