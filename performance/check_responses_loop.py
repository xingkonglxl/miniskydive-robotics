#!/usr/bin/env python3
"""Offline Responses loop checks through the CLI, HTTP requests and run logs."""

import base64
import io
import json
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from PIL import Image

import claude_sim_mcp as mcp
import responses_loop_bench as loop
from skydive_agent.llm import responses_bridge as bridge


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buffer, "JPEG")
    return buffer.getvalue()


RESET, ACT, OBS = [jpeg(color) for color in ("red", "blue", "green")]
EXPECTED = {
    "adaptive": [[], [RESET], [RESET, ACT], [OBS], [RESET, ACT, OBS], [OBS]],
    "latest": [[], [RESET], [ACT], [OBS], [OBS]],
    "full": [[], [RESET], [RESET, ACT], [RESET, ACT, OBS], [RESET, ACT, OBS]],
}


class FakeWorker:
    def __init__(self, root, control, log):
        self.root = root
        self.images = iter((RESET, ACT, OBS))

    def start(self):
        pass

    def close(self):
        pass

    def _call(self, function):
        return function(None)

    def capture_named(self, name):
        if self.failure == "verify_fail":
            raise OSError("private details")
        (self.root / name).write_bytes(self.image)
        return {"path": name, "bytes": len(self.image), "state": {}}


def check_cli_options():
    args = ["--out-dir", "run", "--model", bridge.DEEPSEEK]
    assert loop.parse_args(args).tier is None
    assert loop.parse_args([*args, "--ui-timeout", "1"]).ui_timeout == 1
    for bad in (
        ["--tier", "priority"],
        ["--ui-timeout", "0"],
        ["--scene", "lift_pot", "--ui-mode", "focus"],
    ):
        with redirect_stderr(io.StringIO()):
            try:
                loop.parse_args([*args, *bad])
            except SystemExit as exc:
                assert exc.code == 2
            else:
                raise AssertionError(f"invalid CLI option was accepted: {bad}")


def check_wire(payload, calls, expected, stale):
    user, *items = payload["input"]
    assert user["role"] == "user" and len(items) == 2 * len(calls)
    assert items[::2] == calls
    frames, images = [], []
    for call, reply in zip(calls, items[1::2]):
        assert reply["type"] == "function_call_output"
        assert reply["call_id"] == call["call_id"]
        assert not any(key.startswith("_") for key in reply)
        output = reply["output"]
        if stale and call == calls[-1]:
            assert isinstance(output, str) and "过期帧" in output
            continue
        if isinstance(output, list):
            assert output[0]["type"] == "input_text"
            for part in output[1:]:
                assert part["type"] == "input_image"
                prefix, data = part["image_url"].split(",", 1)
                assert prefix == "data:image/jpeg;base64"
                images.append(base64.b64decode(data, validate=True))
            output = output[0]["text"]
        receipt = json.loads(output)
        if call["name"] == "recall":
            assert receipt["image_order"] == frames and receipt["frame"] == frames[-1]
        else:
            frames.append(receipt["frame"])
    assert images == expected
    return frames


def check(history, failure=None, *, force_review=False):
    expected = EXPECTED[history]
    adaptive = history == "adaptive"
    tools = {"reset", "act", "observe"} | ({"recall"} if adaptive else set())
    calls = []

    def handler(request):
        body = json.loads(request.read())
        assert {tool["name"] for tool in body["tools"]} == tools
        index = len(calls)
        final = index == len(expected) - 1
        frames = check_wire(body, calls, expected[index], final)
        if failure == "early":
            name, answer = None, "完成"
        elif index == 0:
            name, args = "reset", {"scene": "spatial03"}
        elif failure == "timeout":
            time.sleep(0.01)
            raise httpx.ReadTimeout("mock timeout", request=request)
        elif failure == "empty" or final:
            name, answer = None, " " if failure == "empty" else "完成"
        elif index == 2:
            name, args = "observe", {}
        elif index == 3 and adaptive:
            name, args = "recall", {"frames": frames[1::-1], "reason": "occlusion"}
        else:
            # Reuse the reset frame after observe to provoke a text-only rejection.
            name, args = "act", {"frame": frames[0], "steps": [[0, 0, -3]]}
        events = []
        if name:
            item = {"type": "function_call", "call_id": f"c{index}", "name": name}
            item["arguments"] = json.dumps(args)
            calls.append(item)
            delta = "response.function_call_arguments.delta"
            events.append({"type": delta, "delta": item["arguments"]})
        else:
            content = [{"type": "output_text", "text": answer}]
            item = {"type": "message", "content": content}  # No first delta.
        model = "gpt-other" if failure == "model_mismatch" else body["model"]
        response = {"model": model, "output": [item]}
        events.append({"type": "response.completed", "response": response})
        stream = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(200, text=stream)

    client = httpx.Client(transport=httpx.MockTransport(handler))

    def run(sim, page, steps, arm=None):
        if failure == "sim_closed" and steps:
            raise RuntimeError("模拟生命周期异常")
        # Exercise the latest-only projection even if a backend emits two images.
        if force_review:
            sim.auto_review = True
        sim.last = {None: ([1.0, 2.0, 3.0], 80.0)}
        sim.worker.image = next(sim.worker.images)
        return sim.worker.image, 7, "模拟故障" if steps else None

    with (
        TemporaryDirectory() as tmp,
        patch.object(mcp.numeric, "make_worker_class", return_value=FakeWorker),
        patch.object(mcp.Simulator, "run", run),
        patch.object(FakeWorker, "failure", failure, create=True),
        patch.object(httpx, "Client", return_value=client),
        patch.object(bridge, "BASE", "http://127.0.0.1:41001/v1"),
        patch.object(bridge, "_authorization", return_value="Bearer test"),
        patch.object(loop, "sleep"),
        redirect_stdout(io.StringIO()),
    ):
        root = Path(tmp) / "run"
        code = loop.main(["--out-dir", str(root), "--history", history])
        summary = json.loads((root / "summary.json").read_text())
        lines = (root / "stats.jsonl").read_text().splitlines()
        models = [r for r in map(json.loads, lines) if r["kind"] == "model_request"]
        stages = summary["stages_ms"]
        assert stages["model_api_total"] == sum(row["api_ms"] for row in models)
        if failure:
            assert code != 0, summary
            assert EXPECTED_ERRORS[failure] in summary["error"], summary
            if failure == "timeout":
                assert models[-1]["failed"] and models[-1]["api_ms"] > 0
                assert stages["final_response"] is None
            elif failure == "sim_closed":
                assert summary["finish"] == "simulator_closed" and len(models) == 2
            elif failure == "verify_fail":
                assert summary["finish"] == "final_message"
                assert not summary["verification"]["captured"]
                assert "private details" not in str(summary)
            elif failure in {"early", "model_mismatch"}:
                assert not summary["tool_counts"]
            return
        assert stages["missing_first_output_requests"] == 1
        assert stages["model_time_to_first_output"] is None
        assert stages["model_after_first_output"] is None
        assert code == 0 and summary["finish"] == "final_message", summary["error"]
        assert summary["images_per_request"] == list(map(len, expected))
        assert summary["batches"] == 1
        assert summary["automatic_reviews"] == int(adaptive or force_review)
        assert summary["recalls"] == summary["automatic_reviews"] + int(adaptive)
        counts = {"reset": 1, "act": 2, "observe": 1}
        if adaptive:
            counts["recall"] = 1
        assert summary["tool_counts"] == counts
        assert summary["verification"]["captured"]
        assert (root / "verified.jpg").read_bytes() == OBS
        assert (root / "final_answer.txt").read_text() == "完成"


EXPECTED_ERRORS = {
    "early": "before resetting",
    "timeout": "ReadTimeout",
    "empty": "empty",
    "sim_closed": "RuntimeError",
    "verify_fail": "verification failed: OSError",
    "model_mismatch": "actual model differs",
}


if __name__ == "__main__":
    check_cli_options()
    for policy in EXPECTED:
        check(policy)
    check("latest", force_review=True)
    for failure in EXPECTED_ERRORS:
        check("adaptive", failure)
    print("PASS Responses CLI checks")
