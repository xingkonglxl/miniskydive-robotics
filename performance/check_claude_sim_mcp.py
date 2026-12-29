"""Exercise both real simulators over MCP stdio. No model or OS input."""

import asyncio
import base64
import io
import json
import math
import os
import subprocess
import sys
import time
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from types import SimpleNamespace

from mcp import ClientSession, StdioServerParameters, stdio_client
from PIL import Image

from claude_sim_mcp import (
    ALL_SCENES,
    DIRECTIONS,
    MAX_BATCHES,
    MAX_RECALLS,
    MAX_TRIAL_MS,
    Act,
    Observe,
    Recall,
    Reset,
    SetGoal,
    Simulator,
    server_config,
    task,
)
from frame_archive import FrameArchive
from launch_claude_sim import (
    REQUESTED_MODEL,
    session_log_path,
    summarize_session,
    report_session,
)
from numeric_bench import (
    DUAL_SCENES,
    GOAL_MAX_LENGTH,
    SCENES,
    normalize_goal,
    resolve_goal,
)
from sim_bench import BlockedAction

CAPTURED = []
RECALLED = []
VIEW_SIZE = {"metric": (1160, 680), "raw": (1280, 828), "compact": (870, 510)}
BAD_STEPS = (
    [[True, 0, 0]],
    ["close"] * 3,
    [[250, 250, 0]],
    [[0, 0, 0]],
    ["click"],
)


async def capture(
    client, name, *, stopped=False, expected_view=None, record=True, **args
):
    res = await client.call_tool(name, args)
    assert bool(res.is_error) == stopped, res.content[0].text
    text, *images = res.content
    info = json.loads(text.text)
    assert bool(info["error"]) == stopped
    assert info["capture_ms"] <= info["tool_ms"]
    expected_view = expected_view or ("raw" if "arms" in info else "metric")
    assert info["view"] == expected_view
    assert info["directions"] == DIRECTIONS["dual" if "arms" in info else expected_view]
    image_order = info.get("image_order", [info["frame"]])
    assert image_order[-1] == info["frame"] and len(images) == len(image_order)
    captured = {item["receipt"]["frame"]: item["image"] for item in CAPTURED}
    decoded = []
    for image, frame_id in zip(images, image_order):
        assert image.mime_type == "image/jpeg"
        raw_image = base64.b64decode(image.data, validate=True)
        with Image.open(io.BytesIO(raw_image)) as frame:
            assert frame.format == "JPEG"
            assert frame.size == VIEW_SIZE[expected_view]
            frame.verify()
        if frame_id in captured:
            assert raw_image == captured[frame_id]
        decoded.append(raw_image)
    if record:
        CAPTURED.append(
            {
                "tool": name,
                "arguments": args,
                "receipt": info,
                "image": decoded[-1],
                "received_images": len(decoded),
            }
        )
    return info


async def rejected(client, frame, steps, **extra):
    res = await client.call_tool("act", {"frame": frame, "steps": steps, **extra})
    assert res.is_error and len(res.content) == 1, "invalid request was executed"


async def reject_bad_batches(client, frame, **extra):
    for bad in BAD_STEPS:
        await rejected(client, frame, [[3, 0, 0], *bad], **extra)


def must_reject_value_error(operation):
    try:
        operation()
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def check_frame_archive():
    for limits, ids in (
        ({"max_frames": 3}, ("f1", "f2", "f3", "f4")),
        ({"max_frames": 4, "max_bytes": 6}, ("a", "b", "c", "d")),
    ):
        archive = FrameArchive(**limits)
        records = [
            archive.add(frame, bytes([index, index]), tool="act")
            for index, frame in enumerate(ids, 1)
        ]
        assert [record.sequence for record in records] == [1, 2, 3, 4]
        assert archive.resolve([ids[2], ids[1]]) == [
            records[1],
            records[2],
        ]
        assert archive.current == records[3] and len(archive) == 3
        must_reject_value_error(lambda: archive.resolve([ids[0]]))

    archive = FrameArchive(max_frames=2)
    archive.add("f1", b"aa", tool="reset")
    second = archive.add("f2", b"bb", tool="act")
    current = archive.add("f3", b"cc", tool="act")
    assert archive.resolve(["f2"]) == [second]
    assert len(archive) == 2 and archive.current == current
    must_reject_value_error(lambda: archive.resolve(["f1"]))
    must_reject_value_error(lambda: archive.add(current.frame, b"x", tool="act"))
    must_reject_value_error(lambda: archive.resolve([]))
    must_reject_value_error(lambda: archive.resolve([current.frame, current.frame]))
    must_reject_value_error(lambda: archive.resolve([current.frame]))
    must_reject_value_error(lambda: archive.resolve(["missing"]))
    must_reject_value_error(lambda: archive.resolve(["f2", "f1", current.frame]))
    budget = FrameArchive(max_frames=2, max_bytes=5)
    must_reject_value_error(lambda: budget.add("large", b"123456", tool="act"))
    archive.reset()
    assert len(archive) == 0 and archive.current is None
    must_reject_value_error(lambda: archive.resolve(["f2"]))
    for bad in ({"max_frames": 1}, {"max_bytes": 0}):
        must_reject_value_error(lambda: FrameArchive(**bad))
    print("PASS frame archive count/byte bounds, ordering and reset isolation")


def check_goal_contract():
    assert normalize_goal("  把红色方块移到目标框  ") == "把红色方块移到目标框"
    assert (
        normalize_goal("  把红色\u3000方块   移到目标框 ") == "把红色 方块 移到目标框"
    )
    boundary = "🥣" * GOAL_MAX_LENGTH
    assert SetGoal(goal=f" {boundary} ").goal == boundary
    for bad in (
        None,
        0,
        "",
        "   ",
        "第一行\n第二行",
        "带\t制表符",
        "\x7f",
        "目标\x85动作",
        "目标\u2028动作",
        "目标\u2029动作",
        "\ud800",
        "x" * (GOAL_MAX_LENGTH + 1),
    ):
        must_reject_value_error(lambda: normalize_goal(bad))
    assert Reset(scene="spatial03", goal="  新目标  ").goal == "新目标"
    assert SetGoal(goal="  新目标  ").goal == "新目标"
    must_reject_value_error(lambda: Reset(scene="spatial03", goal=""))
    must_reject_value_error(lambda: SetGoal(goal=""))
    custom = "把桌上的任意物体移到指定位置"
    prompt = task("spatial03", goal=custom)
    assert custom in prompt
    assert "黑碗" not in prompt and "白盘" not in prompt
    assert "set_goal(goal=...)" in prompt and "不要为了换目标 reset" in prompt
    assert "以新回执的 finish_instruction 为准" in prompt
    assert "目标达成后保持夹紧" not in prompt
    keep = task("spatial03", goal=custom, hold=True)
    assert "目标达成后保持夹紧" in keep
    assert "以新回执的 finish_instruction 为准" in keep
    continuing = task("lift_pot", goal="保持水平放回桌面", initialized=True)
    assert "reset" not in continuing and "set_goal" not in continuing
    assert "目标达成后保持夹紧" not in continuing
    assert "目标达成后保持夹紧" in task("lift_pot")
    assert resolve_goal("lift_pot") == (DUAL_SCENES["lift_pot"], True)
    assert resolve_goal("lift_pot", "保持水平放回桌面")[1] is None
    assert resolve_goal("spatial03", "保持夹持", True)[1] is True
    print("PASS generic goal validation and prompt contract")


def check_recall_limit():
    sim = Simulator(Path("."))
    sim.worker = SimpleNamespace()
    sim.scene = "spatial03"
    sim.archive.add("earlier", b"jpeg", tool="reset")
    sim.archive.add("current", b"jpeg", tool="act")
    for count in range(1, MAX_RECALLS + 1):
        response = sim.call(
            "recall", Recall(frames=["earlier"], reason="failure_review")
        )
        assert not response["isError"] and len(response["content"]) == 3
        assert json.loads(response["content"][0]["text"])["recalls"] == count
        assert sim.archive.current.frame == "current" and sim.batches == 0
    rejected_recall = sim.call("recall", Recall(frames=["earlier"], reason="occlusion"))
    assert rejected_recall["isError"] and len(rejected_recall["content"]) == 1
    print(f"PASS recall is read-only and capped at {MAX_RECALLS} calls")


def check_auto_review():
    class Worker:
        def __init__(self):
            self.calls = 0

        def close(self):
            pass

        def _call(self, operation):
            self.calls += 1
            return f"after-{self.calls}".encode(), 2, "动作失败"

    def make_sim(*, auto_review=True, records=(), recalls=0):
        sim = Simulator(Path("."), limit_trial=True, auto_review=auto_review)
        sim.worker = Worker()
        sim.scene = "spatial03"
        sim.last = {None: ([0.0, 0.0, 100.0], 80.0)}
        sim.first_frame = time.perf_counter()
        for frame, image in records:
            sim.archive.add(frame, image, tool="reset")
        sim.recalls = recalls
        return sim

    def call(sim, frame):
        response = sim.call("act", Act(frame=frame, steps=[[1, 0, 0]]))
        if response["isError"] and len(response["content"]) == 1:
            return response, {}, []
        info = json.loads(response["content"][0]["text"])
        images = [
            base64.b64decode(block["data"], validate=True)
            for block in response["content"][1:]
        ]
        return response, info, images

    sim = make_sim(records=(("before", b"before-image"),))
    response, info, images = call(sim, "before")
    assert response["isError"] and info["batches"] == 1 and sim.batches == 1
    assert info["image_order"] == ["before", info["frame"]]
    assert info["auto_review"] == {
        "reason": "failure_review",
        "recalled": [
            {"frame": "before", "sequence": 1, "tool": "reset", "error": None}
        ],
        "current": {
            "frame": info["frame"],
            "sequence": 2,
            "tool": "act",
            "error": "动作失败",
        },
        "image_order": ["before", info["frame"]],
        "recalls": 1,
    }
    assert images == [b"before-image", b"after-1"]
    assert sim.recalls == 1

    first_frame = info["frame"]
    response, info, images = call(sim, first_frame)
    assert response["isError"] and sim.batches == 2 and sim.recalls == 2
    assert info["image_order"] == [first_frame, info["frame"]]
    assert images == [b"after-1", b"after-2"]

    sim = make_sim(auto_review=False, records=(("before", b"before-image"),))
    response, info, images = call(sim, "before")
    assert response["isError"] and len(images) == 1 and images == [b"after-1"]
    assert "auto_review" not in info and "image_order" not in info
    assert sim.recalls == 0 and sim.batches == 1

    sim = make_sim(records=())
    response, _, images = call(sim, "unarchived")
    assert response["isError"] and not images and sim.recalls == 0

    sim = make_sim(
        records=(("before", b"before-image"),),
        recalls=MAX_RECALLS,
    )
    _, info, images = call(sim, "before")
    assert len(images) == 1 and "auto_review" not in info
    assert sim.recalls == MAX_RECALLS and sim.batches == 1
    print("PASS auto-review ordering, cap, disable switch and batch accounting")


async def recall_frames(client, frames, *, current, reason, expected):
    res = await client.call_tool("recall", {"frames": frames, "reason": reason})
    assert not res.is_error, res.content[0].text
    info = json.loads(res.content[0].text)
    assert (
        info["frame"] == current["frame"] and info["frame_seq"] == current["frame_seq"]
    )
    assert info["reason"] == reason
    assert info["image_order"] == expected
    assert len(res.content) == len(expected) + 1
    captured = {item["receipt"]["frame"]: item["image"] for item in CAPTURED}
    for content, frame in zip(res.content[1:], expected):
        assert content.type == "image" and content.mime_type == "image/jpeg"
        raw = base64.b64decode(content.data, validate=True)
        assert raw == captured[frame]
    RECALLED.append(
        {
            "arguments": {"frames": frames, "reason": reason},
            "receipt": info,
        }
    )
    return info


async def recall_rejected(client, frames, *, reason):
    res = await client.call_tool("recall", {"frames": frames, "reason": reason})
    assert res.is_error and len(res.content) == 1, res.content


def arm_pose(info, side):
    assert set(info["arms"]) == {"left", "right"}
    arm = info["arms"][side]
    return arm["xyz_mm"], arm["gripper_mm"]


def assert_displacement(before, after, side, target, tolerance=0.5):
    start_xyz, _ = arm_pose(before, side)
    end_xyz, _ = arm_pose(after, side)
    moved = [end - start for start, end in zip(start_xyz, end_xyz)]
    assert math.dist(moved, target) < tolerance, (side, moved, target)


async def check_single_arm(client):
    stale_after_reset = None
    for scene, goal in SCENES.items():
        initial = await capture(client, "reset", scene=scene)
        assert initial["scene"] == scene and initial["goal"] == goal
        assert initial["elapsed_ms"] == 0
        assert "arms" not in initial and len(initial["xyz_mm"]) == 3
        moved = await capture(client, "act", frame=initial["frame"], steps=[[3, 0, 0]])
        assert abs(moved["xyz_mm"][0] - initial["xyz_mm"][0] - 3) < 0.1
        await rejected(client, initial["frame"], [[3, 0, 0]])
        returned = await capture(
            client, "act", frame=moved["frame"], steps=[[-3, 0, 0]]
        )
        stale_after_reset = returned["frame"]
        assert math.dist(initial["xyz_mm"], returned["xyz_mm"]) < 0.1
        print("PASS single", scene, "reset, frame freshness and reversible movement")

    initial = await capture(client, "reset", scene="spatial03")
    await recall_rejected(client, [stale_after_reset], reason="failure_review")
    await rejected(client, initial["frame"], [[3, 0, 0]], arm="left")
    await reject_bad_batches(client, initial["frame"])
    await rejected(client, initial["frame"], [[3, 0, 0]], arm="middle")
    now = await capture(client, "observe")
    assert now["xyz_mm"] == initial["xyz_mm"]
    await rejected(client, initial["frame"], ["close"])

    blocked = await capture(
        client,
        "act",
        frame=now["frame"],
        steps=[[0, 0, -275], "close"],
        stopped=True,
    )
    assert blocked["gripper_mm"] == 80 and blocked["xyz_mm"] == now["xyz_mm"]
    assert blocked["image_order"] == [now["frame"], blocked["frame"]]
    assert blocked["auto_review"]["image_order"] == blocked["image_order"]
    assert blocked["auto_review"]["recalls"] == 1
    empty = await capture(
        client,
        "act",
        frame=blocked["frame"],
        steps=["close", [5, 0, 0]],
        stopped=True,
    )
    assert empty["xyz_mm"] == now["xyz_mm"] and empty["gripper_mm"] < 0.5
    assert empty["image_order"] == [blocked["frame"], empty["frame"]]
    assert empty["auto_review"]["recalls"] == 2
    failed_recall = await recall_frames(
        client,
        [blocked["frame"], now["frame"]],
        current=empty,
        reason="failure_review",
        expected=[now["frame"], blocked["frame"], empty["frame"]],
    )
    assert failed_recall["recalls"] == 3
    assert [item["tool"] for item in failed_recall["recalled"]] == ["observe", "act"]
    assert failed_recall["recalled"][1]["error"]
    assert "空抓" in failed_recall["current"]["error"]
    for stale in (blocked, now, initial):
        await rejected(client, stale["frame"], ["open"])
    for bad_frames in (
        [],
        [now["frame"], now["frame"]],
        [empty["frame"]],
        ["0000000000000000"],
        [initial["frame"], now["frame"], blocked["frame"]],
    ):
        await recall_rejected(client, bad_frames, reason="occlusion")
    await recall_rejected(client, [initial["frame"]], reason="invalid")
    opened = await capture(client, "act", frame=empty["frame"], steps=["open"])
    assert opened["gripper_mm"] == 80 and "auto_review" not in opened

    def check_markers(info, top_y):
        with Image.open(io.BytesIO(CAPTURED[-1]["image"])) as image:
            # Sample the four diagonal arcs, away from either dashed axis.
            for x, y in [(320, top_y), (902, round(370 - info["xyz_mm"][2]))]:
                for dx, dy in ((-6, -6), (-6, 6), (6, -6), (6, 6)):
                    arc = image.crop((x + dx - 2, y + dy - 2, x + dx + 2, y + dy + 2))
                    pixels = arc.load()
                    assert any(
                        pixels[px, py][0] > 135
                        and pixels[px, py][0] > pixels[px, py][1] + 60
                        and pixels[px, py][0] > pixels[px, py][2] + 35
                        for py in range(arc.height)
                        for px in range(arc.width)
                    ), (x, y, dx, dy)
            # Adjacent 50 mm vertical grid lines are 50 px apart (1 px/mm).
            gray = image.convert("L")
            for x in (370, 420):
                assert (
                    sum(
                        gray.getpixel((x, y)) + 20 < gray.getpixel((x + 4, y))
                        for y in range(65, 600)
                    )
                    > 100
                ), x

    check_markers(opened, 360)
    # After the top camera stops following Y at 100 mm, +20 mm moves the
    # crosshair up 20 pixels. The fixed side elevation still tracks Z.
    moved = await capture(client, "act", frame=opened["frame"], steps=[[0, 120, -60]])
    assert abs(moved["xyz_mm"][1] - 120) < 0.5
    check_markers(moved, 340)
    print("PASS metric TCP projection, height and grid spacing")
    print("PASS single batch validation, blocked motion, empty grasp and recovery")
    print(
        "PASS MCP recall ordering, byte identity, stale-frame rejection and reset isolation"
    )


async def check_alternate_view(view):
    server = StdioServerParameters(**server_config(view=view))
    async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        initial = await capture(
            client, "reset", scene="spatial03", expected_view=view, record=False
        )
        moved = await capture(
            client,
            "act",
            frame=initial["frame"],
            steps=[[3, 0, 0]],
            expected_view=view,
            record=False,
        )
        assert abs(moved["xyz_mm"][0] - initial["xyz_mm"][0] - 3) < 0.1
        observed = await capture(client, "observe", expected_view=view, record=False)
        assert observed["xyz_mm"] == moved["xyz_mm"]
    print(f"PASS {view} single-arm screenshots, motion and directions")


async def check_goal_switching(client):
    first_goal = "把桌上的目标物移到指定区域，再按新画面核对"
    second_goal = "把刚移动的物体取出来并放到旁边的空位"

    initial = await capture(client, "reset", scene="spatial03")
    moved = await capture(client, "act", frame=initial["frame"], steps=[[4, -2, 1]])
    switched = await capture(client, "set_goal", goal=first_goal)
    assert switched["scene"] == "spatial03" and switched["goal"] == first_goal
    assert switched["goal_changed"] and switched["layout_reset"] is False
    assert "结束时依据当前目标语义" in switched["finish_instruction"]
    assert switched["batches"] == 0 and switched["elapsed_ms"] == 0
    assert switched["frame_seq"] == 1 and switched["hold"] is None
    assert math.dist(switched["xyz_mm"], moved["xyz_mm"]) < 0.5
    assert switched["gripper_mm"] == moved["gripper_mm"]
    await rejected(client, moved["frame"], [[1, 0, 0]])
    await recall_rejected(client, [moved["frame"]], reason="failure_review")
    resumed = await capture(client, "act", frame=switched["frame"], steps=[[1, 0, 0]])
    assert abs(resumed["xyz_mm"][0] - switched["xyz_mm"][0] - 1) < 0.1

    changed_again = await capture(client, "set_goal", goal=second_goal)
    assert changed_again["goal"] == second_goal and changed_again["batches"] == 0
    initial_custom = await capture(client, "reset", scene="spatial03", goal=first_goal)
    assert initial_custom["goal"] == first_goal and initial_custom["elapsed_ms"] == 0
    restored = await capture(client, "reset", scene="spatial03")
    assert restored["goal"] == SCENES["spatial03"]

    dual_initial = await capture(client, "reset", scene="lift_pot")
    dual_moved = await capture(
        client,
        "act",
        frame=dual_initial["frame"],
        steps=[[3, 1, 0]],
        arm="left",
    )
    dual_switched = await capture(client, "set_goal", goal=first_goal)
    assert dual_switched["goal"] == first_goal
    assert dual_switched["layout_reset"] is False and dual_switched["batches"] == 0
    for side in ("left", "right"):
        assert arm_pose(dual_switched, side) == arm_pose(dual_moved, side)
    await rejected(client, dual_moved["frame"], [[1, 0, 0]], arm="both")
    await recall_rejected(client, [dual_moved["frame"]], reason="failure_review")
    dual_resumed = await capture(
        client,
        "act",
        frame=dual_switched["frame"],
        steps=[[0, 2, 0]],
        arm="right",
    )
    assert_displacement(dual_switched, dual_resumed, "right", [0, 2, 0])
    print("PASS goal changes preserve single/dual pose and invalidate prior frames")


async def check_dual_arm(client):
    for scene, goal in DUAL_SCENES.items():
        initial = await capture(client, "reset", scene=scene)
        assert initial["scene"] == scene and initial["goal"] == goal
        assert initial["elapsed_ms"] == 0
        assert "xyz_mm" not in initial and "gripper_mm" not in initial

        await rejected(client, initial["frame"], [[3, 0, 0]])
        await rejected(client, initial["frame"], [[3, 0, 0]], arm="middle")
        left = await capture(
            client,
            "act",
            frame=initial["frame"],
            steps=[[3, 0, 0]],
            arm="left",
        )
        assert_displacement(initial, left, "left", [3, 0, 0])
        assert_displacement(initial, left, "right", [0, 0, 0], tolerance=0.1)
        await rejected(client, initial["frame"], [[0, 3, 0]], arm="right")

        right = await capture(
            client,
            "act",
            frame=left["frame"],
            steps=[[0, 3, 0]],
            arm="right",
        )
        assert_displacement(left, right, "right", [0, 3, 0])
        assert_displacement(left, right, "left", [0, 0, 0], tolerance=0.1)
        if scene == "lift_pot":
            recall = await recall_frames(
                client,
                [left["frame"], initial["frame"]],
                current=right,
                reason="multiple_objects",
                expected=[initial["frame"], left["frame"], right["frame"]],
            )
            assert recall["view"] == "raw"
            assert [item["tool"] for item in recall["recalled"]] == ["reset", "act"]
            for stale in (initial, left):
                await rejected(client, stale["frame"], [[0, 0, 5]], arm="both")

        both = await capture(
            client,
            "act",
            frame=right["frame"],
            steps=[[0, 0, 5]],
            arm="both",
        )
        assert_displacement(right, both, "left", [0, 0, 5])
        assert_displacement(right, both, "right", [0, 0, 5])

        # Returning to an independent arm must disable synchronous control.
        separate = await capture(
            client,
            "act",
            frame=both["frame"],
            steps=[[-1, 0, 0]],
            arm="left",
        )
        assert_displacement(both, separate, "left", [-1, 0, 0])
        assert_displacement(both, separate, "right", [0, 0, 0], tolerance=0.1)
        print("PASS dual", scene, "independent, synchronous and switch-back motion")

    # Malformed requests from either single- or dual-arm schemas reject safely.
    initial = await capture(client, "reset", scene="lift_pot")
    await reject_bad_batches(client, initial["frame"], arm="both")

    # An unreachable linked move must commit neither arm nor the following close.
    blocked = await capture(
        client,
        "act",
        frame=initial["frame"],
        steps=[[-300, 0, 0], "close"],
        arm="both",
        stopped=True,
    )
    for side in ("left", "right"):
        start_xyz, start_gap = arm_pose(initial, side)
        end_xyz, end_gap = arm_pose(blocked, side)
        assert end_xyz == start_xyz and end_gap == start_gap
    assert blocked["image_order"] == [initial["frame"], blocked["frame"]]
    assert blocked["auto_review"]["recalls"] == 1

    # Recover in the same synchronous mode while the rejection alert would
    # otherwise still be visible; the visible world button clears it first.
    opened_both = await capture(
        client, "act", frame=blocked["frame"], steps=["open"], arm="both"
    )
    for side in ("left", "right"):
        assert arm_pose(opened_both, side)[1] == 80

    # Close one arm above the handle, then verify batch abort and independent
    # recovery.
    empty = await capture(
        client,
        "act",
        frame=opened_both["frame"],
        steps=["close", [0, 0, 3]],
        arm="left",
        stopped=True,
    )
    assert arm_pose(empty, "left")[1] < 0.5
    assert arm_pose(empty, "right")[1] == 80
    assert arm_pose(empty, "left")[0] == arm_pose(blocked, "left")[0]
    assert empty["image_order"] == [opened_both["frame"], empty["frame"]]
    assert empty["auto_review"]["recalls"] == 2
    opened = await capture(
        client, "act", frame=empty["frame"], steps=["open"], arm="left"
    )
    assert arm_pose(opened, "left")[1] == 80 and "auto_review" not in opened
    print("PASS dual batch validation, atomic rejection, empty grasp and recovery")

    # Verify the visible synchronous controls actually close on both pot handles
    # and carry the pot through a full lift-and-release sequence.
    start = await capture(client, "reset", scene="lift_pot")
    lowered = await capture(
        client,
        "act",
        frame=start["frame"],
        steps=[[0, 0, -120]],
        arm="both",
    )
    for side in ("left", "right"):
        assert_displacement(start, lowered, side, [0, 0, -120])
    closed = await capture(
        client,
        "act",
        frame=lowered["frame"],
        steps=["close"],
        arm="both",
    )
    for side in ("left", "right"):
        gap = arm_pose(closed, side)[1]
        assert 30 < gap < 42, (side, gap)
    lifted = await capture(
        client,
        "act",
        frame=closed["frame"],
        steps=[[0, 0, 120]],
        arm="both",
    )
    for side in ("left", "right"):
        start_z = arm_pose(start, side)[0][2]
        lifted_z = arm_pose(lifted, side)[0][2]
        assert abs(lifted_z - start_z) < 2.5, (side, lifted_z, start_z)
        assert 30 < arm_pose(lifted, side)[1] < 42
    assert lifted["hold"] is True
    changed = await capture(client, "set_goal", goal="保持当前高度并松开双爪")
    assert changed["hold"] is None and changed["frame_seq"] == 1
    assert "结束时依据当前目标语义" in changed["finish_instruction"]
    for side in ("left", "right"):
        assert_displacement(lifted, changed, side, [0, 0, 0])
        assert 30 < arm_pose(changed, side)[1] < 42
    await rejected(client, lifted["frame"], ["open"], arm="both")
    released = await capture(
        client,
        "act",
        frame=changed["frame"],
        steps=["open"],
        arm="both",
    )
    for side in ("left", "right"):
        assert arm_pose(released, side)[1] == 80
    print("PASS dual synchronous pot grasp, lift and release")

    restored = await capture(client, "reset", scene="spatial03")
    await recall_rejected(client, [released["frame"]], reason="failure_review")
    assert restored["view"] == "metric"
    print("PASS dual-to-single switch restores the requested metric view")


def check_launcher_views():
    script = Path(__file__).resolve().with_name("launch_claude_sim.py")

    def printed(scene, view, *options):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                "--claude",
                sys.executable,
                "--scene",
                scene,
                "--effort",
                "low",
                "--view",
                view,
                "--print-command",
                *options,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        payload = json.loads(result.stdout)
        argv = payload["claude_argv"]
        config = json.loads(argv[argv.index("--mcp-config") + 1])
        return payload, config["mcpServers"]["single_arm"]["args"]

    for scene, view, uses_grid in (
        ("spatial03", "metric", True),
        ("spatial03", "compact", True),
        ("spatial03", "raw", False),
        ("lift_pot", "metric", False),
    ):
        payload, args = printed(scene, view)
        argv = payload["claude_argv"]
        assert (
            Path(payload["cwd"]).absolute()
            == (Path(gettempdir()) / "claude-sim-run").absolute()
        )
        assert argv[argv.index("--model") + 1] == REQUESTED_MODEL
        assert "--settings" not in argv
        assert args[args.index("--view") + 1] == view
        assert args[args.index("--scene") + 1] == scene
        assert "--limit-trial" in args
        assert ("一格50mm" in payload["prompt"]) == uses_grid
        assert "mcp__single_arm__recall" in argv
        assert "recall" in payload["prompt"] and "reason" in payload["prompt"]

    custom_goal = "把左侧物体移到右侧空位"
    payload, args = printed("spatial03", "compact", "--goal", custom_goal)
    assert custom_goal in payload["prompt"]
    assert "--goal=" + custom_goal in args
    assert "黑碗" not in payload["prompt"] and "白盘" not in payload["prompt"]

    for model in ("claude-opus-5-5", "claude-sonnet-5-6"):
        for flag in ("--fast", "--standard"):
            payload, _ = printed("spatial03", "compact", "--model", model, flag)
            argv = payload["claude_argv"]
            assert argv[argv.index("--model") + 1] == model
            assert json.loads(argv[argv.index("--settings") + 1]) == {
                "fastMode": flag == "--fast"
            }

    with TemporaryDirectory(prefix="claude-session-meta-") as tmp:
        projects = Path(tmp) / "projects"
        workdir = Path("/private/tmp/claude-sim-run")
        log = session_log_path("test", workdir, projects)
        assert log == projects / "-private-tmp-claude-sim-run/test.jsonl"
        log.parent.mkdir(parents=True)
        reply = {
            "type": "assistant",
            "effort": "low",
            "message": {"model": REQUESTED_MODEL, "usage": {"speed": "standard"}},
        }
        other = "claude-opus-5"
        records = [
            {"type": "api-request", "querySource": "repl_main_thread", "params": {}},
            {
                "type": "api-request",
                "querySource": "other",
                "params": {"speed": "fast"},
            },
            {"type": "user", "message": {"content": "private"}},
            dict(reply, message={"model": "<synthetic>"}, effort="high"),
            dict(reply, isSidechain=True, message={"model": "unrelated"}),
            dict(
                reply,
                isApiErrorMessage=True,
                message={
                    "model": "claude-sonnet-5-6",
                    "usage": {"speed": "fast"},
                },
            ),
            reply,
            reply,
            dict(reply, message={"model": other}),
        ]
        log.write_text("\n".join(map(json.dumps, records)) + "\n{", encoding="utf-8")
        assert summarize_session(log) == {
            "models": {REQUESTED_MODEL, other},
            "efforts": {"low"},
            "speeds": {"standard", "未记录"},
            "requests": {"未标 fast"},
        }
        output = io.StringIO()
        with redirect_stdout(output):
            report_session(log, fast_requested=True)
        summary = output.getvalue()
        assert "不一致" in summary and "Fast" in summary and "private" not in summary
    print("PASS launcher view prompts and local model metadata summary")


def check_cli_recording():
    script = Path(__file__).resolve().with_name("claude_sim_mcp.py")
    assert "--record-dir" not in server_config()["args"]
    assert "--ready-file" not in server_config()["args"]
    assert server_config()["args"][-2:] == ["--view", "metric"]
    assert server_config(view="raw")["args"][-2:] == ["--view", "raw"]
    limited = server_config(view="raw", limit_trial=True)["args"]
    assert limited[-3:] == ["--view", "raw", "--limit-trial"]
    assert "--limit-trial" not in server_config()["args"]
    for invalid in (
        lambda: server_config(view="other"),
        lambda: server_config(scene="missing"),
        lambda: server_config(goal="   "),
        lambda: Simulator(Path("."), view="other"),
    ):
        must_reject_value_error(invalid)
    with TemporaryDirectory(prefix="claude-sim-record-cli-") as tmp:
        ready_file = Path(tmp) / "tools-ready"
        ready_config = server_config(
            ready_file=ready_file, scene="block", goal="  -X方向移动夹爪  "
        )
        assert ready_config["args"][-2:] == [
            "--ready-file",
            str(ready_file.absolute()),
        ]
        assert ready_config["args"][-5:-2] == [
            "--scene",
            "block",
            "--goal=-X方向移动夹爪",
        ]
        env = {**os.environ, **ready_config["env"]}
        process = subprocess.Popen(
            [ready_config["command"], *ready_config["args"]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        initialize = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "check", "version": "1"},
            },
        }
        process.stdin.write(json.dumps(initialize) + "\n")
        process.stdin.flush()
        assert json.loads(process.stdout.readline())["id"] == 1
        assert not ready_file.exists(), "ready marker appeared before tools/list"
        tools_list = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        process.stdin.write(json.dumps(tools_list) + "\n")
        process.stdin.flush()
        listed = json.loads(process.stdout.readline())
        assert listed["id"] == 2 and len(listed["result"]["tools"]) == 5
        reset = next(t for t in listed["result"]["tools"] if t["name"] == "reset")
        assert reset["inputSchema"]["properties"]["scene"]["enum"] == ["block"]
        set_goal = next(t for t in listed["result"]["tools"] if t["name"] == "set_goal")
        assert set_goal["inputSchema"]["properties"]["goal"]["maxLength"] == (
            GOAL_MAX_LENGTH
        )
        wrong = {"name": "reset", "arguments": {"scene": "lift_pot"}}
        call = dict(tools_list, id=3, method="tools/call", params=wrong)
        process.stdin.write(json.dumps(call) + "\n")
        process.stdin.flush()
        denied = json.loads(process.stdout.readline())["result"]
        assert denied["isError"] and "核对场景" in denied["content"][0]["text"]
        deadline = time.monotonic() + 2
        while not ready_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready_file.is_file()
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        process.stdout.close()
        process.stderr.close()

        new_dir = Path(tmp) / "missing-parent" / "run"
        emitted = subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                "--print-config",
                "--record-dir",
                str(new_dir),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        config = json.loads(emitted.stdout)["mcpServers"]["single_arm"]
        assert config["args"][-2:] == ["--record-dir", str(new_dir.absolute())]
        assert config["args"][-4:-2] == ["--view", "metric"]
        assert not new_dir.exists() and not new_dir.parent.exists()

        raw_dir = Path(tmp) / "raw-run"
        emitted = subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                "--print-config",
                "--view",
                "raw",
                "--record-dir",
                str(raw_dir),
                "--limit-trial",
                "--goal",
                "  自定义当前目标  ",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        config = json.loads(emitted.stdout)["mcpServers"]["single_arm"]
        assert config["args"][-6:-4] == [
            "--view",
            "raw",
        ]
        assert config["args"][-4:-1] == [
            "--limit-trial",
            "--goal=自定义当前目标",
            "--record-dir",
        ]
        assert not raw_dir.exists()

        existing = Path(tmp) / "existing"
        existing.mkdir()
        marker = existing / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        refused = subprocess.run(
            [sys.executable, "-B", str(script), "--record-dir", str(existing)],
            input="",
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert refused.returncode != 0
        assert "无法创建记录目录" in refused.stderr
        assert marker.read_text(encoding="utf-8") == "keep"
        assert list(existing.iterdir()) == [marker]
    print("PASS record-dir config no-create, exclusive create and refusal")


class GuardProbe:
    """Minimal visible-state fake for grasp interlock state transitions."""

    def __init__(self, dual=False):
        self.sim = Simulator(Path("."))
        self.sim.dual = dual
        self.sim.worker = SimpleNamespace(_wait_stable=self.wait_stable)
        self.sim.current_readings = self.readings
        if dual:
            self.sim.ensure_dual_mode = lambda page, arm: None
            self.sim.submit_dual = self.submit
        else:
            self.sim.submit_single = self.submit
        sides = ("left", "right") if dual else (None,)
        self.values = {side: ([0.0, 0.0, 100.0], 36.0) for side in sides}
        self.submissions = 0
        self.drop_on_move = False
        self.shortfall = 0.0
        self.timed_out = False

    def wait_stable(self, page):
        if self.timed_out:
            self.values[None] = (self.values[None][0], 0.1)
            raise BlockedAction("动作未稳定，请核对下一帧")

    def readings(self, page):
        return self.values.copy()

    def submit(self, page, step, arm=None):
        self.submissions += 1
        sides = ("left", "right") if arm == "both" else (arm,)
        for side in sides:
            xyz, gap = self.values[side]
            if step == "open":
                self.values[side] = (xyz, 80.0)
                continue
            moved = [value + delta for value, delta in zip(xyz, step)]
            moved[2] -= self.shortfall
            self.values[side] = (moved, 0.0 if self.drop_on_move else gap)
        if self.shortfall and step != "open":
            return f"未到位 · 偏差 {self.shortfall} mm"

    def assert_blocked(self, page, arm=None):
        before = self.submissions
        issue = self.sim.execute(page, [5, 0, 0], arm)
        assert issue and "禁止继续平移" in issue and self.submissions == before


def check_grasp_guard():
    page = object()

    for shortfall in (0.0, 2.5):
        probe = GuardProbe()
        sim = probe.sim
        probe.drop_on_move = True
        probe.shortfall = shortfall
        issue = sim.execute(page, [0, 0, 20], None)
        assert issue and "0.5 mm 以下" in issue and "禁止继续平移" in issue
        assert ("未到位" in issue) == bool(shortfall)
        assert probe.values[None][0][2] == 120 - shortfall
        probe.assert_blocked(page)
        assert sim.execute(page, "open", None) is None
        assert not sim.grasp_lost and not sim.lifted_grasp
        probe.drop_on_move = False
        probe.shortfall = 0.0
        assert sim.execute(page, [0, 0, 1], None) is None
        assert None not in sim.lifted_grasp, "open gripper must not count as a grasp"

    # A slip that appears after the lifting frame must still block the next move.
    probe = GuardProbe()
    sim = probe.sim
    assert sim.execute(page, [0, 0, 20], None) is None
    assert None in sim.lifted_grasp
    probe.values[None] = (probe.values[None][0], 0.0)
    probe.assert_blocked(page)

    # Dual-arm loss is tracked per side and blocks both-left and linked moves.
    probe = GuardProbe(dual=True)
    sim = probe.sim
    assert sim.execute(page, [0, 0, 20], "left") is None
    assert sim.lifted_grasp == {"left"}
    probe.values["left"] = (probe.values["left"][0], 0.0)
    for arm in ("left", "both"):
        probe.assert_blocked(page, arm)
    assert sim.execute(page, [0, 0, 1], "right") is None
    assert probe.values["right"][1] == 36.0
    assert sim.execute(page, "open", "left") is None
    assert "left" not in sim.grasp_lost

    # A stable-wait timeout must not discard a grasp loss detected in its final
    # reading and allow the next translation to bypass the interlock.
    probe = GuardProbe()
    sim = probe.sim
    assert sim.execute(page, [0, 0, 20], None) is None
    assert sim.lifted_grasp == {None}
    probe.timed_out = True
    issue = sim.execute(page, [5, 0, 0], None)
    assert issue and "禁止继续平移" in issue
    assert None in sim.grasp_lost and None not in sim.lifted_grasp
    probe.timed_out = False
    probe.assert_blocked(page)
    print("PASS grasp loss blocks further translation and recovers on open")


def check_pose_freshness():
    page = object()
    probe = GuardProbe()
    sim = probe.sim
    sim.last = probe.readings(page)
    xyz = sim.last[None][0]
    for gap, stale in ((35.5, False), (35.4, True), (65, True)):
        probe.values[None] = (xyz, gap)
        assert sim.pose_changed(page) == stale, gap

    probe.values[None] = (xyz, 36)
    assert sim.execute(page, [0, 0, 10], None) is None
    xyz = probe.values[None][0]
    for old, gap, stale in (
        (36, 35, False),
        (36, 34.9, True),  # 3% relative cap
        (69.2, 67.7, False),
        (69.2, 67.6, True),  # 1.5 mm absolute cap
        (36, 36.6, True),
        (36, 65, True),  # no extra opening allowed
        (79.4, 79.5, True),
        (79.5, 79.4, True),  # crossed open boundary
    ):
        sim.last = {None: (xyz, old)}
        probe.values[None] = (xyz, gap)
        assert sim.pose_changed(page) == stale, (old, gap)
    sim.last = {None: (xyz, 36)}
    probe.values[None] = ([0.4, 0.4, xyz[2]], 35)
    assert sim.pose_changed(page)
    sim.last = {None: (xyz, 0.6)}
    probe.values[None] = (xyz, 0.4)
    assert sim.pose_changed(page)
    # A transient drop caught by the frame guard must latch even if the gap rebounds.
    probe.values[None] = (xyz, 36)
    probe.assert_blocked(page)
    assert sim.execute(page, "open", None) is None

    # Every batch requires a fresh frame, including a release-only open.
    stale = [xyz[0] + 0.58, xyz[1], xyz[2]]
    one_pixel_jpeg = b"jpeg"
    fake_page = SimpleNamespace(screenshot=lambda **kwargs: one_pixel_jpeg)
    for steps in (["open"], ["open", [0, 0, 1]]):
        probe = GuardProbe()
        sim = probe.sim
        sim.last = {None: (xyz, 80)}
        probe.values[None] = (stale, 80)
        assert sim.pose_changed(page)
        sim.requested_view = "raw"
        before = probe.submissions
        image, _, issue = sim.run(fake_page, steps)
        assert image == one_pixel_jpeg and "读数已变化" in issue
        assert probe.submissions == before and probe.values[None] == (stale, 80)

    probe = GuardProbe(dual=True)
    sim = probe.sim
    assert sim.execute(page, [0, 0, 10], "both") is None
    sim.last = probe.readings(page)
    for side in ("left", "right"):
        probe.values[side] = (sim.last[side][0], 35)
        assert sim.pose_changed(page)
        probe.values[side] = sim.last[side]
    sim.last = probe.readings(page)
    for side in ("left", "right"):
        xyz_side = [sim.last[side][0][0] + 0.58, *sim.last[side][0][1:]]
        probe.values[side] = (xyz_side, 80)
        assert sim.pose_changed(page)
        probe.values[side] = sim.last[side]
    print("PASS stale TCP, width limits, lifted settling, slip and dual-arm guards")


def check_trial_limit():
    from time import perf_counter

    class Worker:
        def close(self):
            pass

        def _call(self, operation):
            return b"jpeg", 0, None

    def make_simulator():
        sim = Simulator(Path("."), limit_trial=True)
        sim.worker = Worker()
        sim.scene = "spatial03"
        sim.last = {None: ([0.0, 0.0, 100.0], 80.0)}
        sim.first_frame = perf_counter()
        sim.archive.add("start", b"jpeg", tool="reset")
        return sim

    def response_info(response):
        return json.loads(response["content"][0]["text"])

    sim = make_simulator()
    for batch in range(1, MAX_BATCHES + 1):
        frame = sim.archive.current.frame
        info = response_info(sim.call("act", Act(frame=frame, steps=[[1, 0, 0]])))
        assert info["batches"] == batch and not info["error"]
    rejected = sim.call("act", Act(frame=sim.archive.current.frame, steps=[[1, 0, 0]]))
    assert rejected["isError"]
    assert sim.batches == MAX_BATCHES
    assert "15 批" in rejected["content"][0]["text"]
    assert not response_info(sim.call("observe", Observe()))["error"]
    assert sim.batches == MAX_BATCHES

    def reset(scene, goal=None):
        sim.archive.reset()
        sim.scene = scene
        sim.goal = goal or ALL_SCENES[scene]
        sim.dual = False
        sim.last = {None: ([0.0, 0.0, 100.0], 80.0)}
        sim.archive.add("start", b"jpeg", tool="reset")
        sim.worker = Worker()

    sim.reset = reset
    info = response_info(sim.call("reset", Reset(scene="block")))
    assert info["scene"] == "block" and info["batches"] == 0
    assert not response_info(
        sim.call("act", Act(frame=info["frame"], steps=[[1, 0, 0]]))
    )["error"]

    sim = make_simulator()
    sim.first_frame -= MAX_TRIAL_MS / 1000 + 0.01
    rejected = sim.call("act", Act(frame=sim.archive.current.frame, steps=[[1, 0, 0]]))
    assert rejected["isError"] and "elapsed_ms" in rejected["content"][0]["text"]
    assert sim.batches == 0
    print("PASS trial limits: 15 batches, timeout, observe and reset")


def check_recording(directory):
    assert directory.is_dir()
    assert RECALLED
    actions_path = directory / "actions.jsonl"
    entries = [
        json.loads(line)
        for line in actions_path.read_text(encoding="utf-8").splitlines()
    ]
    assert entries and len(entries) == len(CAPTURED)
    expected_files = {
        "actions.jsonl",
        "recalls.jsonl",
        *(entry["image"] for entry in entries),
    }
    assert {path.name for path in directory.iterdir()} == expected_files
    for sequence, (entry, captured) in enumerate(zip(entries, CAPTURED), 1):
        assert entry["sequence"] == sequence
        assert entry["tool"] == captured["tool"]
        assert entry["arguments"] == captured["arguments"]
        assert entry["receipt"] == captured["receipt"]
        assert entry["is_error"] == bool(captured["receipt"]["error"])
        assert datetime.fromisoformat(entry["recorded_at"]).tzinfo is not None
        assert entry["image"].startswith(f"{sequence:06d}-{entry['tool']}")
        assert entry["image"].endswith(".jpg")
        assert (directory / entry["image"]).read_bytes() == captured["image"]
        assert captured["received_images"] == len(
            entry["receipt"].get("image_order", [entry["receipt"]["frame"]])
        )
    recalls = [
        json.loads(line)
        for line in (directory / "recalls.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(recalls) == len(RECALLED)
    for sequence, (entry, captured) in enumerate(zip(recalls, RECALLED), 1):
        assert entry["sequence"] == sequence
        assert entry["arguments"] == captured["arguments"]
        assert entry["receipt"] == captured["receipt"]
        assert datetime.fromisoformat(entry["recorded_at"]).tzinfo is not None
    assert any(entry["is_error"] for entry in entries)
    auto_reviews = [entry for entry in entries if "auto_review" in entry["receipt"]]
    assert auto_reviews
    assert all(
        entry["receipt"]["auto_review"]["image_order"]
        == entry["receipt"]["image_order"]
        for entry in auto_reviews
    )
    print("PASS recording contains accepted actions, recalls, receipts and exact JPEGs")


async def check(client):
    await client.initialize()
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == {"reset", "set_goal", "observe", "act", "recall"}
    scene_schema = tools["reset"].input_schema["properties"]["scene"]
    assert set(scene_schema["enum"]) == set(ALL_SCENES)
    assert set(tools["act"].input_schema["properties"]["arm"]["anyOf"][0]["enum"]) == {
        "left",
        "right",
        "both",
    }
    assert "Follow the frame's directions" in tools["act"].description
    assert "Does not move the robot" in tools["recall"].description
    assert "without resetting" in tools["set_goal"].description
    await check_single_arm(client)
    await check_dual_arm(client)
    await check_goal_switching(client)


async def main():
    check_cli_recording()
    check_launcher_views()
    check_frame_archive()
    check_goal_contract()
    check_recall_limit()
    check_auto_review()
    check_grasp_guard()
    check_pose_freshness()
    check_trial_limit()
    for view in ("raw", "compact"):
        await check_alternate_view(view)
    CAPTURED.clear()
    RECALLED.clear()
    with TemporaryDirectory(prefix="claude-sim-record-") as tmp:
        record_dir = Path(tmp) / "run"
        server = StdioServerParameters(**server_config(record_dir))
        async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
            await check(client)
        check_recording(record_dir)


if __name__ == "__main__":
    asyncio.run(main())
