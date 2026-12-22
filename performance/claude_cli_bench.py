r"""Official Claude Code streaming transport for the isolated numeric benchmark.

Only use after the organization permits non-interactive image requests.
From performance/:
  python -B numeric_bench.py --code-root ../miniskydive/src \
  --model claude-opus-5-6 --effort low --claude-fast --control numeric --group-xyz \
  --label opus-low --out-dir claude-runs/opus-low

One CLI launch per request is included in timings. Check returned_models and
speed before comparing Fast runs. Use --self-test for an offline fixture.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import sys
import tempfile
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from time import perf_counter


def request(messages, limit):
    # numeric_bench selects the MiniSkydive code root before loading the client.
    from skydive_agent.llm import company_responses

    items = company_responses.convert(messages, image_limit=limit)
    if not items or items[0]["role"] != "system" or items[-1]["role"] != "user":
        raise ValueError("unexpected simulator history")
    # The CLI receives one user message. Label prior turns to prevent replay.
    parts = []
    for index, item in enumerate(items[1:], 1):
        label = (
            "current request" if index == len(items) - 1 else f"prior {item['role']}"
        )
        parts.append({"type": "text", "text": f"\n[{label}]\n"})
        content = item["content"]
        if isinstance(content, str):
            parts.append({"type": "text", "text": content})
            continue
        for part in content:
            if part["type"] == "input_text":
                parts.append({"type": "text", "text": part["text"]})
                continue
            header, data = part["image_url"].split(",", 1)
            if header not in ("data:image/jpeg;base64", "data:image/png;base64"):
                raise ValueError("expected a JPEG or PNG simulator screenshot")
            parts.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": header[5:-7],
                        "data": data,
                    },
                }
            )
    if not any(p["type"] == "image" for p in parts):
        raise ValueError("simulator screenshot required")
    return items[0]["content"], parts


@asynccontextmanager
async def _process(row, system, parts, binary):
    cmd = [
        binary,
        "-p",
        "--setting-sources",
        "user",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--model",
        row["model"],
        "--effort",
        row["effort"],
        "--settings",
        json.dumps({"fastMode": row["fast_requested"]}),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
    ]
    if system is not None:
        cmd.extend(["--system-prompt", system])
    message = dict(
        type="user", parent_tool_use_id=None, message=dict(role="user", content=parts)
    )
    with tempfile.TemporaryDirectory() as cwd:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024,
            env={**os.environ, "CLAUDE_CODE_MAX_RETRIES": "0"},
        )
        try:
            proc.stdin.write((json.dumps(message) + "\n").encode())
            await proc.stdin.drain()
            proc.stdin.close()
            yield proc.stdout
            if await proc.wait():
                raise RuntimeError("Claude CLI exited unsuccessfully")
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.communicate()


def _result(event, row):
    # Neither error text nor the full provider event belongs in diagnostics.
    usage = event.get("usage") or {}
    row["fast_mode_state"] = event.get("fast_mode_state")
    row["speed"] = usage.get("speed")
    row["returned_models"] = list(event.get("modelUsage") or {})
    if event.get("is_error") or event.get("subtype") != "success":
        status = re.search(r"(?<!\d)[45]\d\d(?!\d)", str(event.get("result")))
        row["http"] = int(status[0]) if status else None
        raise RuntimeError(f"Claude CLI failed, HTTP {row['http']}")
    row["usage"] = {
        k: usage[k]
        for k in (
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
        if isinstance(usage.get(k), int)
    }
    return event.get("result") or ""


async def _chunks(stdout, row):
    async for line in stdout:
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("subtype") == "init":
            row["init_fast"] = event.get("fast_mode_state")
        elif event.get("subtype") == "api_retry":
            row["http"] = event.get("error_status")
            raise RuntimeError("Claude CLI attempted retry")
        elif event.get("type") == "stream_event":
            delta = (event.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                yield delta["text"]
        elif event.get("type") == "result":
            answer = _result(event, row)
            if answer and row["ttft_ms"] is None:
                yield answer
    if "usage" not in row or row["ttft_ms"] is None:
        raise RuntimeError("Claude CLI returned no usable completion")


async def stream_cli(row, system, parts, *, binary="claude", timeout=75):
    start = perf_counter()
    row.update(ok=False, ttft_ms=None, fast_mode_state=None, speed=None)
    try:
        async with (
            asyncio.timeout(timeout),
            _process(row, system, parts, binary) as stdout,
        ):
            async for text in _chunks(stdout, row):
                if row["ttft_ms"] is None:
                    row["ttft_ms"] = round((perf_counter() - start) * 1000, 2)
                yield text
        row["ok"] = True
    finally:
        row["elapsed_ms"] = round((perf_counter() - start) * 1000, 2)


class ClaudeCLI:
    def __init__(self, model, effort, fast, out_dir, *, binary="claude"):
        self.model, self.effort, self.fast = model, effort, fast
        self.binary = binary
        self.log = out_dir / "claude-calls.jsonl"
        self.calls = []
        self.last_usage = {}
        self.last_ttft_ms = None

    async def _stream(self, messages, *, review):
        if self.calls and not self.calls[-1]["ok"]:
            raise RuntimeError("Claude benchmark stopped after failed request")
        self.last_usage, self.last_ttft_ms = {}, None
        row = dict(
            kind="review" if review else "action",
            model=self.model,
            effort=self.effort,
            fast_requested=self.fast,
        )
        limit = {"low": 3 if review else 2, "medium": 4, "high": 6}[self.effort]
        system, parts = request(messages, limit)
        try:
            async with aclosing(
                stream_cli(row, system, parts, binary=self.binary)
            ) as stream:
                async for text in stream:
                    self.last_ttft_ms = row["ttft_ms"]
                    yield text
            self.last_usage = dict(
                row["usage"], speed=row["speed"], fast_mode_state=row["fast_mode_state"]
            )
        finally:
            self.calls.append(row)
            with self.log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")

    def stream_fast_action(self, messages):
        return self._stream(messages, review=False)

    async def reflect_low_thinking(self, messages):
        from skydive_agent.llm.client import LLMCallResult

        parts = [s async for s in self._stream(messages, review=True)]
        return LLMCallResult(
            content="".join(parts),
            usage=self.last_usage,
            elapsed_ms=self.calls[-1]["elapsed_ms"],
            ttft_ms=self.last_ttft_ms,
        )


async def _self_test(tmp: Path) -> None:
    fake = tmp / "fake-claude"
    fake.write_text(
        "#!" + sys.executable + "\n"
        "import json, sys\n"
        "payload = json.loads(sys.stdin.readline())\n"
        "assert payload['type'] == 'user' and any(p['type']=='image' for p in payload['message']['content'])\n"
        "argv = sys.argv[1:]\n"
        "assert argv[argv.index('--setting-sources') + 1] == 'user'\n"
        "fast = json.loads(argv[argv.index('--settings') + 1])['fastMode']\n"
        "print(json.dumps({'subtype':'init','fast_mode_state':'on' if fast else 'off'}), flush=True)\n"
        "print(json.dumps({'type':'stream_event','event':{'delta':{'type':'text_delta','text':'done \"ok\"'}}}), flush=True)\n"
        "print(json.dumps({'type':'result','subtype':'success','is_error':False,'fast_mode_state':'on' if fast else 'off','usage':{'input_tokens':12,'output_tokens':2,'speed':'fast' if fast else 'standard'},'modelUsage':{'fixture':{}}}), flush=True)",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    messages = [
        {"role": "system", "content": "system"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "look"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AA=="},
                },
            ],
        },
    ]
    for fast in (True, False):
        out = tmp / f"run-{fast}"
        out.mkdir()
        cli = ClaudeCLI("claude-opus-5-6", "low", fast, out, binary=str(fake))
        result = await cli.reflect_low_thinking(messages)
        assert result.content == 'done "ok"'
        assert [s async for s in cli.stream_fast_action(messages)] == ['done "ok"']
        assert cli.calls[0]["fast_requested"] is fast
        assert cli.calls[0]["fast_mode_state"] == ("on" if fast else "off")
        assert cli.calls[0]["speed"] == ("fast" if fast else "standard")
        assert cli.calls[0]["ok"] and cli.calls[0]["ttft_ms"] is not None
    fake.write_text(
        "#!" + sys.executable + "\nimport sys\nsys.stdin.read()\n"
        """print('{"type":"result","is_error":true,"result":"HTTP 500 content omitted","usage":{"speed":"standard"},"fast_mode_state":"off"}')\n"""
    )
    cli = ClaudeCLI("claude-sonnet-5-6", "high", True, tmp, binary=str(fake))
    for reason in ("HTTP 500", "stopped after"):
        try:
            await cli.reflect_low_thinking(messages)
        except RuntimeError as err:
            assert reason in str(err)
        else:
            raise AssertionError("failed gateway must not emit an action")
    assert len(cli.calls) == 1 and not cli.calls[0]["ok"]
    assert (
        cli.calls[0]["speed"] == "standard" and cli.calls[0]["fast_mode_state"] == "off"
    )
    assert "content omitted" not in cli.log.read_text()
    print("claude_cli_bench self-test: ok")


if __name__ == "__main__":
    if sys.argv[1:] != ["--self-test"]:
        raise SystemExit("usage: claude_cli_bench.py --self-test")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "miniskydive/src"))
    with tempfile.TemporaryDirectory() as td:
        asyncio.run(_self_test(Path(td)))
