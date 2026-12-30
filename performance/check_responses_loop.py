#!/usr/bin/env python3
"""Offline Responses loop checks through the CLI, HTTP requests and run logs."""

import base64
import io
import json
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock, patch

import httpx
from PIL import Image

import claude_sim_mcp as mcp
import numeric_bench as numeric
import responses_loop_bench as loop
from skydive_agent.llm import responses_bridge as bridge


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buffer, "JPEG")
    return buffer.getvalue()


RESET, ACT, OBS = [jpeg(color) for color in ("red", "blue", "green")]
FINAL_FRAME = jpeg("white")
EXPECTED = {
    "adaptive": [[RESET], [RESET, ACT], [OBS], [RESET, ACT, OBS], [OBS]],
    "latest": [[RESET], [ACT], [OBS], [OBS]],
    "full": [[RESET], [RESET, ACT], [RESET, ACT, OBS], [RESET, ACT, OBS]],
}


class FakeWorker:
    failure = None

    def __init__(self, root, control, log):
        self.root = root
        self.images = iter((RESET, ACT, OBS))
        self.page = FakePage()

    def start(self):
        pass

    def close(self):
        pass

    def _call(self, function):
        return function(self.page)

    def capture_named(self, name):
        if self.failure == "verify_fail":
            raise OSError("private details")
        (self.root / name).write_bytes(self.image)
        return {
            "path": name,
            "bytes": len(self.image),
            "state": self.page.state.copy(),
        }


class FakePage:
    def __init__(self):
        self.state = {}

    def evaluate(self, script, argument=None):
        if script == "window.skydive.getState()":
            return self.state.copy()
        if "api.setInstruction(goal)" in script:
            self.state["instruction"] = argument
            return self.state.copy()
        raise AssertionError("unexpected page script")


def check_cli_options():
    args = ["--out-dir", "run", "--model", bridge.DEEPSEEK]
    assert loop.parse_args(args).tier is None
    assert loop.parse_args([*args, "--ui-timeout", "1"]).ui_timeout == 1
    custom = loop.parse_args([*args, "--goal", "  把苹果放进盘子  "])
    assert custom.goal == ["把苹果放进盘子"] and custom.keep_closed is None
    assert loop.parse_args([*args, "--keep-closed"]).keep_closed is True
    assert loop.parse_args([*args, "--release"]).keep_closed is False
    for bad in (
        ["--tier", "priority"],
        ["--ui-timeout", "0"],
        ["--scene", "lift_pot", "--ui-mode", "focus"],
        ["--goal", "   "],
        ["--goal", "x" * 301],
        ["--keep-closed", "--release"],
        ["--goal", "夹住", "--goal", "松手", "--keep-closed"],
    ):
        with redirect_stderr(io.StringIO()):
            try:
                loop.parse_args([*args, *bad])
            except SystemExit as exc:
                assert exc.code == 2
            else:
                raise AssertionError(f"invalid CLI option was accepted: {bad}")


def check_wire(payload, calls, expected, goal, stale=None):
    user, *items, vision = payload["input"]
    assert user["role"] == vision["role"] == "user"
    images = []
    for part in vision["content"]:
        assert part["type"] == "input_image"
        prefix, data = part["image_url"].split(",", 1)
        assert prefix == "data:image/jpeg;base64"
        images.append(base64.b64decode(data, validate=True))
    assert images == expected

    prompt, initial = user["content"].rsplit("\n初始观察：", 1)
    assert goal in prompt and "reset(" not in prompt
    first = json.loads(initial)
    assert first["goal"] == goal and first["batches"] == first["elapsed_ms"] == 0
    frames = [first["frame"]]
    assert len(items) == 2 * len(calls) and items[::2] == calls
    for call, reply in zip(calls, items[1::2]):
        assert reply["type"] == "function_call_output"
        assert reply["call_id"] == call["call_id"]
        assert not any(key.startswith("_") for key in reply)
        output = reply["output"]
        assert isinstance(output, str)
        if call == stale:
            assert "过期帧" in output
            continue
        receipt = json.loads(output)
        assert receipt["goal"] == goal
        if call["name"] == "recall":
            assert receipt["image_order"] == frames and receipt["frame"] == frames[-1]
        else:
            frames.append(receipt["frame"])
    return frames


def reply(
    model, calls, name=None, args=None, answer="完成", *, status=None, error=None
):
    events = []
    if name:
        item = {
            "type": "function_call",
            "call_id": f"c{len(calls)}",
            "name": name,
            "arguments": json.dumps(args),
        }
        calls.append(item)
        events.append(
            {
                "type": "response.function_call_arguments.delta",
                "delta": item["arguments"],
            }
        )
    else:
        content = [{"type": "output_text", "text": answer}]
        item = {"type": "message", "content": content}
    response = {"model": model, "output": [item]}
    if status is not None:
        response["status"] = status
    if error is not None:
        response["error"] = error
    events.append({"type": "response.completed", "response": response})
    stream = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, text=stream)


def run_offline(root, argv, handler, run, failure=None):
    client = httpx.Client
    with (
        patch.object(
            mcp.numeric, "make_worker_class", return_value=FakeWorker
        ) as factory,
        patch.object(mcp.Simulator, "run", run),
        patch.object(FakeWorker, "failure", failure),
        patch.object(FakeWorker, "close") as close,
        patch.object(
            httpx,
            "Client",
            side_effect=lambda **kw: client(transport=httpx.MockTransport(handler)),
        ),
        patch.object(bridge, "BASE", "http://127.0.0.1:41001/v1"),
        patch.object(bridge, "_authorization", return_value="Bearer test"),
        patch.object(loop, "sleep"),
        redirect_stdout(io.StringIO()),
    ):
        code = loop.main(["--out-dir", str(root), *argv])
        factory.assert_called_once()
        close.assert_called_once()
        return code


def check(history, failure=None, *, force_review=False, goal=None):
    expected = EXPECTED[history]
    adaptive = history == "adaptive"
    default_goal = mcp.ALL_SCENES["spatial03"]
    expected_goal = goal or default_goal
    goal_source = "custom" if goal is not None else "catalog"
    tools = {"act", "observe"} | ({"recall"} if adaptive else set())
    calls = []

    def handler(request):
        body = json.loads(request.read())
        assert {tool["name"] for tool in body["tools"]} == tools
        if goal is not None:
            assert default_goal not in body["input"][0]["content"]
        index = len(calls)
        final = index == len(expected) - 1
        frames = check_wire(
            body, calls, expected[index], expected_goal, calls[-1] if final else None
        )
        model = "gpt-other" if failure == "model_mismatch" else body["model"]
        if failure == "reset":
            return reply(model, calls, "reset", {"scene": "spatial03"})
        if failure == "set_goal":
            return reply(model, calls, "set_goal", {"goal": "模型替换目标"})
        if failure == "timeout":
            time.sleep(0.01)
            raise httpx.ReadTimeout("mock timeout", request=request)
        if failure == "status_conflict":
            return reply(model, calls, answer="完成", status="incomplete")
        if failure == "completed_error":
            return reply(model, calls, answer="完成", error={"message": "failed"})
        if failure == "empty" or final:
            return reply(model, calls, answer=" " if failure == "empty" else "完成")
        if index == 1:
            return reply(model, calls, "observe", {})
        if index == 2 and adaptive:
            return reply(
                model, calls, "recall", {"frames": frames[1::-1], "reason": "occlusion"}
            )
        # Reuse the reset frame after observe to provoke a text-only rejection.
        return reply(model, calls, "act", {"frame": frames[0], "steps": [[0, 0, -3]]})

    def run(sim, page, steps, arm=None):
        if failure == "sim_closed" and steps:
            raise RuntimeError("模拟生命周期异常")
        # Exercise the latest-only projection even if a backend emits two images.
        if force_review:
            sim.auto_review = True
        sim.last = {None: ([1.0, 2.0, 3.0], 80.0)}
        sim.worker.image = next(sim.worker.images)
        sim.worker.page.state.update(instruction=sim.goal)
        return sim.worker.image, 7, "模拟故障" if steps else None

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "run"
        argv = ["--history", history]
        if goal is not None:
            argv.extend(["--goal", goal])
        code = run_offline(root, argv, handler, run, failure)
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
                assert summary["finish"] == "simulator_closed" and len(models) == 1
            elif failure == "verify_fail":
                assert summary["finish"] == "final_message"
                assert not summary["verification"]["captured"]
                assert "private details" not in str(summary)
            elif failure in {"reset", "set_goal", "model_mismatch"}:
                assert summary["tool_counts"] == {"reset": 1}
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
        assert summary["goal"] == expected_goal
        assert summary["goal_source"] == goal_source
        final_state = json.loads((root / "final_state.json").read_text())
        assert final_state["instruction"] == expected_goal


EXPECTED_ERRORS = {
    "reset": "disabled tool",
    "set_goal": "disabled tool",
    "timeout": "ReadTimeout",
    "empty": "empty",
    "sim_closed": "RuntimeError",
    "verify_fail": "verification failed: OSError",
    "model_mismatch": "actual model differs",
    "status_conflict": "model response status incomplete",
    "completed_error": "model response contains error",
}


def check_catalog():
    assert "lift_pot" in numeric.HOLD_SCENES
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "src" / "catalog.js"
        path.parent.mkdir()
        first = {"id": "spatial03", "instruction": "放置物体", "items": [[1, 2, 3]]}
        second = {"id": "lift", "instruction": "抬起物体", "hold": True}
        data = {"single": [first], "dual": [second]}
        prefix = "window.RobotScenes = "
        path.write_text(prefix + json.dumps(data) + ";", encoding="utf-8")
        assert numeric.load_scenes(path) == (
            {"spatial03": "放置物体"},
            {"lift": "抬起物体"},
            {"lift"},
        )
        options = [
            f"--web-root={tmp}",
            f"--code-root={tmp}",
            f"--out-dir={tmp}",
            "--label=custom",
            "--control=numeric",
        ]
        with patch.object(numeric.loop_bench, "prepare_case"):
            with patch.object(numeric, "load_scenes", side_effect=AssertionError):
                default = numeric.parse_args([*options[1:], "--scene=spatial03"])
                assert default.catalog is numeric.DEFAULT_CATALOG
            args = numeric.parse_args([*options, "--scene=lift"])
            resolved = numeric.resolve_goal(args.scene, catalog=args.catalog)
            assert resolved == ("抬起物体", True)
            for bad in (["--scene", "lift_pot"], ["--compact-ui"]):
                with redirect_stderr(io.StringIO()):
                    try:
                        numeric.parse_args([*options, "--scene", "lift", *bad])
                    except SystemExit as exc:
                        assert exc.code == 2
                    else:
                        raise AssertionError(f"invalid custom scene accepted: {bad}")
        worker_cls = numeric.make_worker_class(mcp.bench, Path(tmp))
        worker = worker_cls.__new__(worker_cls)
        page = Mock()
        page.evaluate.return_value = {"sceneId": "spatial03", "instruction": "放置物体"}
        assert worker._initial_state(page)["instruction"] == "放置物体"
        for change in ({"id": "spatial03"}, {"id": "../bad"}, {"hold": 1}):
            data["dual"] = [second | change]
            path.write_text(prefix + json.dumps(data) + ";", encoding="utf-8")
            try:
                numeric.load_scenes(path)
            except ValueError:
                continue
            raise AssertionError(f"invalid catalog accepted: {change}")
        for bad in (None, {"single": [None], "dual": [second]}):
            path.write_text(prefix + json.dumps(bad) + ";", encoding="utf-8")
            try:
                numeric.load_scenes(path)
            except ValueError:
                continue
            raise AssertionError(f"invalid catalog root accepted: {bad}")
        try:
            numeric.load_scenes(path.with_name("missing.js"))
        except ValueError:
            pass
        else:
            raise AssertionError("missing catalog accepted")
    print("PASS custom --web-root: catalog, arm type, changed goals and hold flags")


def check_goal_switch():
    goals = ["把苹果放进盘子", "再把梨放到苹果旁边"]
    images = [(RESET, ACT), (OBS, FINAL_FRAME)]
    round_index = 0
    calls = []
    prior_frame = None

    def handler(request):
        nonlocal prior_frame, round_index
        body = json.loads(request.read())
        model = body["model"]
        index = len(calls)
        stale = calls[0] if round_index and calls else None
        # Only the second round starts with a deliberately stale action.
        moved = index > int(stale is not None)
        frame = images[round_index][moved]
        frames = check_wire(body, calls, [frame], goals[round_index], stale)
        if round_index and not calls:
            assert goals[0] not in body["input"][0]["content"]
            assert prior_frame not in request.content.decode()
            return reply(
                model, calls, "act", {"frame": prior_frame, "steps": [[5, 0, 0]]}
            )
        if not moved:
            return reply(
                model, calls, "act", {"frame": frames[0], "steps": [[2, 0, 0]]}
            )
        prior_frame = frames[-1]
        calls.clear()
        round_index += 1
        return reply(model, calls)

    def run(sim, page, steps, arm=None):
        if not page.state:
            page.state.update(instruction=sim.goal, x=0)
        if steps:
            page.state["x"] += steps[0][0]
        sim.last = {None: ([page.state["x"], 2.0, 3.0], 80.0)}
        sim.worker.image = images[round_index][bool(steps)]
        return sim.worker.image, 7, None

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "run"
        argv = ["--scene", "apple_dish", "--goal", goals[0], "--goal", goals[1]]
        assert run_offline(root, argv, handler, run) == 0 and round_index == 2
        for i, initial in enumerate(["reset", "set_goal"]):
            folder = root / f"round-{i + 1:02d}"
            summary = json.loads((folder / "summary.json").read_text())
            assert summary["tool_counts"] == {initial: 1, "act": 1 + i}
            assert summary["goal"] == goals[i] and summary["goal_source"] == "custom"
            assert summary["batches"] == 1 and summary["keep_closed"] is None
            state = json.loads((folder / "final_state.json").read_text())
            assert state["instruction"] == goals[i] and state["x"] == 2 * (i + 1)
            assert (folder / "verified.jpg").read_bytes() == images[i][1]
            evidence = folder / "evidence" / "actions.jsonl"
            first, last = map(json.loads, evidence.read_text().splitlines())
            assert first["tool"] == initial and last["receipt"]["goal"] == goals[i]
            assert first["receipt"]["finish_instruction"] == numeric.finish_instruction(
                None
            )
            if i:
                assert first["receipt"]["layout_reset"] is False
                assert first["receipt"]["xyz_mm"][0] == 2
    print(
        "PASS host-only goal changes, same pose and separate history, images, timing and evidence"
    )


def check_duplex(case):
    """Only the browser and HTTP are fake. The last XYZ must allow overlap."""
    overlap = Barrier(2, timeout=3)
    calls = []
    x, image = 0, RESET

    def move(sim, page, step):
        nonlocal x, image
        x += step[0] + (0.375 if case == "pose" else 0)
        image = ACT
        if case == "rejected":
            return "move rejected"

    def capture(sim, page):
        nonlocal x
        page.state.setdefault("sceneId", sim.scene)
        page.state.setdefault("instruction", sim.goal)
        if case == "drift" and sim.pending_settle and sim.archive.current.sequence == 2:
            x = 44
        sim.worker.image = image
        return image, 1

    def settle(worker, page, **options):
        nonlocal x, image
        if options:
            return
        if case != "rejected":
            overlap.wait()
        if case in {"unstable", "rejected"}:
            raise mcp.bench.BlockedAction("timeout")
        if case == "goal":
            page.state["instruction"] = "new goal"
        if case == "pose":
            x += 0.375  # Small drift, but now 0.75 mm from the target.
        if case == "visual":
            image = OBS  # Unchanged pose but the object moved.

    def handler(request):
        body = json.loads(request.read())
        model, items = body["model"], body["input"]
        if not calls:
            frame = check_wire(body, calls, [RESET], mcp.ALL_SCENES["spatial03"])[0]
            return reply(model, calls, "act", {"frame": frame, "steps": [[2, 0, 0]]})
        if items[-2].get("role") == "user":
            assert len(items) == 5  # No speculative action entered the history.
            data = items[-1]["content"][0]["image_url"].split(",")[1]
            assert base64.b64decode(data) == image
            return reply(model, calls, answer="复核后完成")
        overlap.wait()
        if case == "api":
            raise httpx.ReadTimeout("mock timeout", request=request)
        if case == "pose":
            frame = json.loads(items[-2]["output"])["frame"]
            return reply(model, calls, "act", {"frame": frame, "steps": [[5, 0, 0]]})
        return reply(model, calls)

    with (
        TemporaryDirectory() as tmp,
        patch.object(mcp, "readings", lambda *_: {None: ([x, 0, 0], 80)}),
        patch.object(mcp.Simulator, "submit_single", move),
        patch.object(mcp.Simulator, "capture", capture),
        patch.object(FakeWorker, "_wait_stable", settle, create=True),
    ):
        root = Path(tmp) / "run"
        code = run_offline(root, ["--duplex"], handler, mcp.Simulator.run)
        result = json.loads((root / "summary.json").read_text())
        assert result["batches"] == 1 and x == {"pose": 2.75, "drift": 44}.get(
            case, 2
        ), result
        answer = root / "final_answer.txt"
        error = {
            "unstable": "did not settle",
            "api": "ReadTimeout",
            "goal": "scene or goal changed",
            "rejected": "BlockedAction",
        }.get(case)
        if error:
            assert code and error in result["error"] and not answer.exists(), result
            return
        stale = case in {"pose", "visual", "drift"}
        assert not code and result["discarded"] == stale, result
        assert result["tool_counts"].get("observe", 0) == stale
        assert answer.read_text() == ("复核后完成" if stale else "完成")


def check_hold_wait():
    hold_scene = "lift_pot"
    cases = [
        (["--scene", "spatial03"], 2),
        *((["--scene", scene], 4) for scene in sorted(numeric.HOLD_SCENES)),
        (["--scene", hold_scene, "--goal", "保持夹持"], 2),
        (["--scene", "spatial03", "--goal", "保持夹持", "--keep-closed"], 4),
        (["--scene", hold_scene, "--release"], 2),
    ]
    for options, expected in cases:
        with TemporaryDirectory() as tmp:
            args = loop.parse_args([*options, "--out-dir", tmp + "/run"])
            trial = loop.Trial(args)
            trial.last_observation_at = 1.0
            trial.sim.worker = FakeWorker(trial.root, "numeric", None)
            trial.sim.worker.image = OBS
            with (
                patch.object(loop, "now", return_value=1.25),
                patch.object(loop, "sleep") as sleep,
            ):
                result = trial.verify()
            assert result["captured"]
            sleep.assert_called_once_with(expected - 0.25)
    print("PASS hold and placement verification wait times")


if __name__ == "__main__":
    check_catalog()
    check_hold_wait()
    check_cli_options()
    for policy in EXPECTED:
        check(policy)
    check("latest", force_review=True)
    for failure in EXPECTED_ERRORS:
        check("adaptive", failure)
    check("adaptive", goal="把红色方块放进盘子")
    check_goal_switch()
    for case in (
        "stable",
        "pose",
        "visual",
        "drift",
        "goal",
        "rejected",
        "unstable",
        "api",
    ):
        check_duplex(case)
    print("PASS Responses CLI checks")
