"""Probe DeepSeek output limits on matrix simulator images, accounting for the 6144 floor."""

import asyncio
import base64
import json
import re
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent


def code(s):
    return str(s) if re.fullmatch("[a-z_0-9.]{1,45}", str(s)) else "other"


def note_failure(e):
    data = e.get("response") or {}
    if e.get("type") not in [
        "response.incomplete",
        "response.failed",
        "error",
    ] and not e.get("error"):
        return
    err = e.get("error") or data.get("error") or {}
    message = str(err.get("message")).lower()
    hints = [
        "token",
        "limit",
        "length",
        "reasoning",
        "connection",
        "timed out",
        "overload",
        "image",
        "upstream",
        "429",
        "rate",
    ]
    print(
        "failure",
        code(e.get("type")),
        code(err.get("code")),
        code((data.get("incomplete_details") or {}).get("reason")),
        "mentions:",
        [v for v in hints if v in message],
        flush=True,
    )


class Probe(httpx.AsyncClient):
    async def send(self, *a, **kw):
        res = await super().send(*a, **kw)
        original = res.aiter_lines

        async def lines():
            async for line in original():
                if line.startswith("data: {"):
                    note_failure(json.loads(line[6:]))
                yield line

        res.aiter_lines = lines
        return res


async def run():
    sys.path.insert(0, str(HERE.parent / "miniskydive" / "src"))
    from skydive_agent.actions.parser import parse_action_line
    from skydive_agent.agent.prompts import system_prompt
    from skydive_agent.config import LLMConfig
    from skydive_agent.llm import responses_bridge as co
    from skydive_agent.llm.client import UnifiedDualModeLLM

    async with Probe(timeout=70, trust_env=False) as http:
        for n in (6144, 12288):
            for mode in ("axis", "button"):
                d = HERE / ("matrix/ds-low-" + mode)
                prompt = json.loads((d / "case.json").read_text())["model_input"]
                u = (
                    "data:image/jpeg;base64,"
                    + base64.b64encode((d / "initial.jpg").read_bytes()).decode()
                )
                cfg = LLMConfig(
                    model=co.DEEPSEEK,
                    base_url=co.require_bridge(),
                    bridge_effort="low",
                    action_max_tokens=n,
                )
                llm = UnifiedDualModeLLM(cfg, http_client=http)
                m = [
                    {"role": "system", "content": system_prompt(False)},
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "[MODE: FAST_ACTION]\nUser request (text): "
                                + prompt
                                + "\nScreenshot resolution: 1280x828 pixels. Emit one GUI command, no prose.",
                            },
                            {"type": "image_url", "image_url": {"url": u}},
                        ],
                    },
                ]
                t = time.monotonic()
                try:
                    out = "".join([x async for x in llm.stream_fast_action(m)])
                    print(
                        mode,
                        n,
                        round(time.monotonic() - t, 2),
                        parse_action_line(out.splitlines()[0]).verb,
                        llm.last_usage.get("completion_tokens"),
                        flush=True,
                    )
                except Exception as e:
                    print(
                        mode,
                        n,
                        round(time.monotonic() - t, 2),
                        type(e).__name__,
                        flush=True,
                    )


if __name__ == "__main__":
    asyncio.run(run())
