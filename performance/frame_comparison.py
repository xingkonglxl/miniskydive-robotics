"""Compare model calls with all versus limited synthetic screenshots."""

import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_installed import PERF, card_message, hit
from verify_models import bridge_config

from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.prompts import system_prompt
from skydive_agent.llm import company_responses as co
from skydive_agent.llm.client import UnifiedDualModeLLM


class Client(httpx.AsyncClient):
    def stream(self, method, url, **kw):
        assert url == co.BASE + "/responses"
        body = kw["json"]
        if self.full:
            body["input"] = co.convert(self.original)
        self.size = len(json.dumps(body, ensure_ascii=False).encode())
        self.images = sum(
            p.get("type") == "input_image"
            for m in body["input"]
            if isinstance(m["content"], list)
            for p in m["content"]
        )
        return super().stream(method, url, **kw)


async def main():
    rows = []
    cfg = bridge_config()
    cfg.company_effort = "low"
    async with Client(timeout=50, trust_env=False) as client:
        llm = UnifiedDualModeLLM(cfg, http_client=client)
        for side in [0, 1]:
            msgs = [{"role": "system", "content": system_prompt(False)}]
            for i in range(10):
                text = (
                    "[MODE: FAST_ACTION] Current screenshot 800x480, click the BLUE button. Output one line click X Y. Use pixels."
                    if i == 9
                    else "[MODE: FAST_ACTION] Sample %s. Wait for the final frame." % i
                )
                msgs.append(card_message((side + 9 - i) % 2, text))
                if i < 9:
                    msgs.append({"role": "assistant", "content": "wait 300"})
            client.original = msgs
            for model in co.MODELS:
                cfg.model = model
                for full in [True, False] if not side else [False, True]:
                    client.full = full
                    row = dict(model=model, pair=side + 1, full=full)
                    try:
                        answer = "".join(
                            [s async for s in llm.stream_fast_action(msgs)]
                        )
                        a = parse_action_line(answer.strip().splitlines()[0])
                        row.update(
                            bytes=client.size,
                            images=client.images,
                            ttft_ms=round(llm.last_ttft_ms),
                            tokens=llm.last_usage.get("input_tokens"),
                            hit=bool(
                                a
                                and a.verb == "click"
                                and hit(side, a.args["x"], a.args["y"])
                            ),
                        )
                    except Exception as e:
                        row.update(error=type(e).__name__)
                    rows.append(row)
                    (PERF / "paired.json").write_text(json.dumps(rows, indent=2))
                    print(row, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
