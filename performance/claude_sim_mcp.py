"""Stdio MCP for native Claude Code. Control only the bundled simulators."""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Annotated, Literal

import playwright
from PIL import Image
from pydantic import BaseModel, BeforeValidator, Field, ValidationError, field_validator

import numeric_bench as numeric
import sim_bench as bench
from frame_archive import FrameArchive


ALL_SCENES = {**numeric.SCENES, **numeric.DUAL_SCENES}
DUAL_SIDES = ("left", "right")
VIEWS = ("metric", "compact", "raw")
MAX_BATCHES = 15
MAX_TRIAL_MS = 180_000
MAX_RECALLS = 6
DIRECTIONS = {
    "metric": (
        "左：腕高正交俯视，右+ΔX、上+ΔY，每格50mm；网格刻度是相对红十字的位移，"
        "目标在左/下则为负、右/上则为正，直接作为增量。红十字=当前TCP控制点，"
        "两指位置看画面里的夹爪。抓取前让两指夹住目标；夹住后按物体中心到目标点的位移。"
        "右上：ΔX-Z侧视，桌面Z=0，红圈=当前TCP高度。右下：原主视角，用于消歧。"
    ),
    "raw": "单臂腕图斜视：+X 上、+Y 左、+Z 上；按两指与目标的相对位置判断，勿只看图面中心",
    "dual": "双臂世界 +X 右、+Y 远、+Z 上",
}
DIRECTIONS["compact"] = DIRECTIONS["metric"]


def task(scene, view="metric", *, recall=True, goal=None, hold=None, initialized=False):
    current_goal, keep_closed = numeric.resolve_goal(scene, goal, hold)
    guide = (
        "看俯视网格与夹爪两指相对目标的位置；一格50mm，网格刻度已是相对红十字的位移，"
        "左/下为负、右/上为正，别再取反或重复减当前坐标。"
        "抓取前确认两指跨在目标两侧；已跨住可直接下降闭合，不必把红十字移到物体中心。"
        "夹住后按物体中心到目标中心估算位移，并用侧视图估计高度；"
        "靠近后从全景核对是否偏移。"
        if view in ("metric", "compact") and scene not in numeric.DUAL_SCENES
        else "根据工具的方向提示、最新相机图像和读数判断位移。"
    )
    review = (
        "仅在遮挡、多物体难辨、失败需溯源时用 recall，指定1–2个早期frame及reason。"
        f"旧图按时间排序，末图为当前图。旧图仅供对照，不要连续回看，最多{MAX_RECALLS}次。"
        if recall
        else ""
    )
    finish_note = numeric.finish_instruction(keep_closed)
    switch_note = (
        ""
        if initialized
        else "若之后 set_goal 换目标，以新回执的 finish_instruction 为准，旧结束方式失效。"
    )
    stop_note = "勿尝试重建布局。" if initialized else "勿 reset 重试。"
    start = (
        "布局已就绪，从附带的最新画面继续。以本轮目标为准，不要重置或自行更改目标。"
        if initialized
        else f'先 reset(scene="{scene}") 初始化固定布局。'
        "仅当用户明确给出新目标时，以 set_goal(goal=...) 更新并看新图，不要为了换目标 reset。"
    )
    return (
        f"只用仿真工具。{start}当前目标：{current_goal.rstrip('。')}。"
        "默认只依据当前最新截图、此前动作的文字回执、工具方向提示和返回读数自行决定动作，"
        "不用其他工具或物体坐标。"
        f"{guide}"
        "看清后合并XYZ接近，按物体可见高度估计夹持Z，水平已对齐时勿横移。"
        "需要新抓取时显式close；读数约80mm表示张开。若已夹持，按新目标继续，不要重复抓取。"
        "相邻安全动作可合并，如闭合与试提。夹取前、试提后、最后均看图核对。空抓时复查水平和高度。"
        f"{finish_note}{switch_note}若回执提示未到位，按新图核对实际位置，勿假设本批已完整执行；"
        "如两指已在目标两侧，可直接原地闭合；否则先抬起再对准，避免在低位横移推挤。"
        "若回执提示读数已变化而拒绝动作，按返回的新图继续下一批，勿仅因此停止。"
        f"{review}"
        "每批直接调用act，用最新frame，steps中可放1–3个增量或开合字符串，勿解释过程。"
        f"最多 {MAX_BATCHES} 批或 elapsed_ms 达 {MAX_TRIAL_MS} 即停止，{stop_note}"
        "最后只简报成败、批数、最后 elapsed_ms。"
    )


class Observe(BaseModel, extra="forbid", strict=True):
    """Return a fresh simulator screenshot and replace the previous frame ID."""


Goal = Annotated[
    str,
    BeforeValidator(numeric.normalize_goal),
    Field(min_length=1, max_length=numeric.GOAL_MAX_LENGTH),
]


class Reset(Observe):
    """Start or restart one layout from the public catalog; an optional goal replaces only the task text."""

    scene: Literal[*ALL_SCENES]
    goal: Goal | None = None


class SetGoal(Observe):
    """Change goal without resetting; preserve pose, return a fresh frame with an overriding finish_instruction, and invalidate old frames."""

    goal: Goal


Delta = Annotated[list[float], Field(min_length=3, max_length=3)]


class Act(Observe):
    """Use the current frame once. Each step is [ΔX,ΔY,ΔZ] in millimetres (length 0.01–300) or 'open'/'close'. Follow the frame's directions. Single-arm scenes omit arm. Dual-arm scenes require arm='left', 'right' or 'both'; 'both' applies the same world delta or grip command synchronously to both arms. Never use a recalled frame id here. Inspect the returned image after gripping/lifting, before release and after retreat. Never run in parallel."""

    frame: str
    steps: list[Delta | Literal["open", "close"]] = Field(min_length=1, max_length=3)
    arm: Literal["left", "right", "both"] | None = None

    @field_validator("steps")
    @classmethod
    def check_steps(cls, steps):
        for step in steps:
            if isinstance(step, list):
                step[:] = [round(x, 2) for x in step]
                if not 0.01 <= math.hypot(*step) <= 300:
                    raise ValueError("Invalid distance")
        return steps


class Recall(BaseModel, extra="forbid", strict=True):
    """Read-only lookup of 1–2 earlier frames from the current reset. Use only when the current frame is occluded, multiple objects or candidates are hard to distinguish, or an action failed and needs diagnosis. Returns selected frames in chronological order followed by the unchanged current frame. Does not move the robot, replace the current frame, or count as an action batch."""

    frames: list[str] = Field(min_length=1, max_length=2)
    reason: Literal["occlusion", "multiple_objects", "failure_review"]


TOOLS = {
    "reset": Reset,
    "set_goal": SetGoal,
    "observe": Observe,
    "act": Act,
    "recall": Recall,
}
VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def result(text, images=(), *, error=False):
    content = [{"type": "text", "text": text}]
    for payload in images:
        content.append(
            {
                "type": "image",
                "mimeType": "image/jpeg",
                "data": base64.b64encode(payload).decode("ascii"),
            }
        )
    return {"content": content, "isError": error}


class Recorder:
    """Create an exclusive output directory and retain accepted MCP frames."""

    def __init__(self, path):
        self.path = path
        self.path.mkdir(parents=True, exist_ok=False, mode=0o700)
        self.sequence = 0
        self.recall_sequence = 0

    def write(self, tool, request, receipt, image):
        self.sequence += 1
        label = f"{self.sequence:06d}-{tool}"
        if tool == "reset":
            label += f"-{request.scene}"
        image_name = label + ".jpg"
        with (self.path / image_name).open("xb") as stream:
            stream.write(image)
        self._append(
            "actions.jsonl",
            self.sequence,
            tool=tool,
            arguments=request.model_dump(exclude_none=True, mode="json"),
            is_error=bool(receipt["error"]),
            receipt=receipt,
            image=image_name,
        )

    def write_recall(self, request, receipt):
        self.recall_sequence += 1
        self._append(
            "recalls.jsonl",
            self.recall_sequence,
            arguments=request.model_dump(exclude_none=True, mode="json"),
            receipt=receipt,
        )

    def _append(self, filename, sequence, **fields):
        entry = {
            "sequence": sequence,
            "recorded_at": datetime.now(timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            **fields,
        }
        with (self.path / filename).open(
            "x" if sequence == 1 else "a", encoding="utf-8"
        ) as stream:
            print(json.dumps(entry, ensure_ascii=False), file=stream)


def readings(page, dual=False, timeout_ms=1500):
    """Read only the visible position and gripper outputs of the active UI."""
    if dual:
        result = {}
        for side in DUAL_SIDES:
            panel = page.locator(f".panel.{side}:visible")
            values = (
                panel.locator(".position output").inner_text(timeout=timeout_ms).split()
            )
            if len(values) != 6 or values[::2] != ["X", "Y", "Z"]:
                raise RuntimeError(f"Missing {side} TCP display")
            raw_gap = panel.locator(".grip output:visible").inner_text(
                timeout=timeout_ms
            )
            result[side] = (
                [float(value) for value in values[1::2]],
                float(raw_gap),
            )
        return result
    xyz = page.locator("#tcpAxes .tcp-current strong:visible").all_inner_texts()
    gap = page.locator("#padWidth:visible").inner_text(timeout=timeout_ms).split()[0]
    if len(xyz) != 3:
        raise RuntimeError("Missing TCP display")
    return {None: ([float(value) for value in xyz], float(gap))}


def revision(page):
    """Read the public UI revision used only to wait for an accepted control."""
    return page.evaluate("window.skydive.getState().revision")


class Simulator:
    """One browser per serial stdio session; the client never chooses the URL."""

    def __init__(
        self,
        root,
        recorder=None,
        view="metric",
        limit_trial=False,
        ui_timeout_ms=1500,
        auto_review=True,
        focus_ui=True,
        trial_scene=None,
        initial_goal=None,
        initial_hold=None,
        duplex=False,
    ):
        if view not in VIEWS:
            raise ValueError(f"unknown view: {view}")
        if not 1 <= ui_timeout_ms <= 30_000:
            raise ValueError("ui_timeout_ms must be between 1 and 30000")
        self.root = root
        self.recorder = recorder
        self.requested_view = view
        self.limit_trial = limit_trial
        self.ui_timeout_ms = ui_timeout_ms
        self.auto_review = auto_review
        self.focus_ui = focus_ui
        self.trial_scene = trial_scene
        self.initial_goal = (
            numeric.normalize_goal(initial_goal) if initial_goal is not None else None
        )
        self.initial_hold = initial_hold
        self.batches = 0
        self.worker = None
        self.scene = None
        self.goal = None
        self.hold = None
        self.dual = False
        self.last = None
        self.first_frame = None
        self.recalls = 0
        self.stable_ms = 0.0
        self.duplex = duplex
        self.pending_settle = {}
        self.archive = FrameArchive()
        self.lifted_grasp = set()
        self.grasp_lost = set()

    @property
    def view(self):
        return "raw" if self.dual else self.requested_view

    def close(self):
        try:
            if self.worker:
                self.worker.close()
        finally:
            self.worker = None
            self.last = None
            self.stable_ms = 0.0
            self.pending_settle = {}
            self.archive.reset()
            self.lifted_grasp.clear()
            self.grasp_lost.clear()

    def reset(self, scene, goal=None):
        configured_goal = self.initial_goal if goal is None else goal
        active_goal, hold = numeric.resolve_goal(
            scene, configured_goal, self.initial_hold
        )
        self.close()
        dual = scene in numeric.DUAL_SCENES
        worker = numeric.make_worker_class(
            bench,
            numeric.DEFAULT_WEB_ROOT,
            scene=scene,
            goal=configured_goal,
            compact_ui=not dual and self.focus_ui,
            focus_ui=self.focus_ui,
        )
        self.worker = worker(
            self.root, "numeric", bench.DiagnosticLog(self.root / "sim.log")
        )
        self.worker.start()
        self.scene = scene
        self.goal = active_goal
        self.hold = hold
        self.dual = dual

    def set_goal(self, goal):
        """Replace the goal in place and invalidate frames from the prior goal."""
        self.worker._call(
            lambda page: page.evaluate(
                """goal => {
              const api = window.skydive;
              if (api.setInstruction(goal).instruction !== goal)
                throw new Error('simulator did not apply the requested goal');
            }""",
                goal,
            )
        )
        self.archive.reset()
        self.last = None
        self.goal = goal
        self.hold = None

    def current_readings(self, page):
        return readings(page, self.dual, self.ui_timeout_ms)

    def ensure_dual_mode(self, page, arm):
        world_button = page.locator("#world")
        # A rejected numeric submit leaves its alert visible for 2.2 s. Clicking
        # this visible mode button clears that alert and any stale input without
        # moving either arm or changing the frame token.
        if (
            world_button.get_attribute("aria-pressed") != "true"
            or page.locator("#message").is_visible()
        ):
            world_button.click(timeout=self.ui_timeout_ms)
        desired = "true" if arm == "both" else "false"
        sync = page.locator("#sync")
        if sync.get_attribute("aria-pressed") != desired:
            sync.click(timeout=self.ui_timeout_ms)
        if sync.get_attribute("aria-pressed") != desired:
            return "无法切换到双臂同步状态"
        if world_button.get_attribute("aria-pressed") != "true":
            return "无法切换到世界坐标系"

    def wait_for_commit(self, page, before, *, timeout_ms=800):
        """Wait for a button/rAF action to create a new public revision."""
        deadline = perf_counter() + timeout_ms / 1000
        while perf_counter() < deadline:
            page.wait_for_timeout(20)
            if revision(page) != before:
                return True
        return revision(page) != before

    def selected_sides(self, arm):
        if not self.dual:
            return (None,)
        return DUAL_SIDES if arm == "both" else (arm,)

    def side_label(self, side):
        return {"left": "左臂", "right": "右臂"}.get(side, "")

    def visible_message(self, page, fallback):
        message = page.locator("#message")
        return (
            message.inner_text(timeout=self.ui_timeout_ms)
            if message.is_visible()
            else fallback
        )

    def submit_xyz(self, page, selector, step):
        field = page.locator(selector)
        field.fill(
            " ".join(f"{value:.2f}" for value in step), timeout=self.ui_timeout_ms
        )
        field.press("Enter", timeout=self.ui_timeout_ms)

    def submit_single(self, page, step):
        if isinstance(step, list):
            if page.locator("#tcpDelta").get_attribute("aria-pressed") != "true":
                return "增量模式未启用"
            self.submit_xyz(page, "#tcpVector", step)
            if page.locator("#tcpHint.error").is_visible():
                return page.locator("#tcpHint").inner_text()
            return None
        selector = "#padOpen" if step == "open" else "#padClose"
        page.locator(selector).click(timeout=self.ui_timeout_ms)
        if page.locator("#toast").is_visible():
            return page.locator("#toast").inner_text()
        return None

    def submit_dual(self, page, step, arm):
        before_revision = revision(page)
        side = "left" if arm == "both" else arm
        if isinstance(step, list):
            self.submit_xyz(page, f"#{side}XYZ", step)
            if revision(page) != before_revision:
                return None
            fallback = "数值输入未执行"
        else:
            page.locator(f'[data-motion="{side}-{step}"]').click(
                timeout=self.ui_timeout_ms
            )
            if self.wait_for_commit(page, before_revision):
                return None
            fallback = "夹爪控制未执行"
        return self.visible_message(page, fallback)

    def wait_stable(self, page, **options):
        started = perf_counter()
        try:
            self.worker._wait_stable(page, **options)
        except bench.BlockedAction as exc:
            return str(exc)
        finally:
            self.stable_ms += (perf_counter() - started) * 1000
        return None

    @staticmethod
    def is_grasp_width(gap):
        return 0.5 <= gap < 79.5

    def mark_grasp_loss(self, sides, values):
        dropped = [side for side in sides if values[side][1] < 0.5]
        self.lifted_grasp.difference_update(dropped)
        self.grasp_lost.update(dropped)
        return dropped

    def grasp_loss_reason(self, sides, *, retained):
        names = "、".join(filter(None, (self.side_label(side) for side in sides)))
        prefix = f"{names}：" if names else ""
        if retained:
            return (
                f"{prefix}夹爪从夹持宽度降至 0.5 mm 以下，疑似脱落；禁止继续平移。"
                "请先张开夹爪或 reset。"
            )
        return f"{prefix}检测到夹爪开度曾降至 0.5 mm 以下，禁止继续平移。请先张开夹爪或 reset。"

    def record_move_grasp(self, step, targets, before_values, after_values):
        held = [side for side in targets if self.is_grasp_width(before_values[side][1])]
        dropped = self.mark_grasp_loss(held, after_values)
        if step[2] > 0:
            self.lifted_grasp.update(
                side
                for side in held
                if after_values[side][0][2] > before_values[side][0][2]
                and self.is_grasp_width(after_values[side][1])
            )
        return dropped

    def execute(self, page, step, arm, *, preview=False):
        targets = self.selected_sides(arm)
        if self.dual:
            issue = self.ensure_dual_mode(page, arm)
            if issue:
                return issue
        before_values = self.current_readings(page)
        self.mark_grasp_loss(self.lifted_grasp, before_values)
        if isinstance(step, list):
            lost = [side for side in targets if side in self.grasp_lost]
            if lost:
                return self.grasp_loss_reason(lost, retained=False)

        if self.dual:
            issue = self.submit_dual(page, step, arm)
        else:
            issue = self.submit_single(page, step)
        # "Not arrived" can mean a partial move. Inspect the final readings
        # even if the page reports an error or the stability wait times out.
        # One quiet sample filters rebound before the provisional screenshot.
        # Only the last XYZ may overlap its full check with the next inference.
        stable_issue = (
            self.wait_stable(page, quiet_ms=50) if preview else self.wait_stable(page)
        )
        after_values = self.current_readings(page)
        if isinstance(step, list):
            dropped = self.record_move_grasp(step, targets, before_values, after_values)
            if dropped:
                reason = self.grasp_loss_reason(dropped, retained=True)
                return f"{reason}页面同时报告：{issue}" if issue else reason
        issue = issue or stable_issue
        if issue:
            return issue
        if isinstance(step, list):
            expected = {}
            for side in targets:
                start = before_values[side][0]
                expected[side] = [v + d for v, d in zip(start, step)]
                error = math.dist(expected[side], after_values[side][0])
                if error > 0.5:
                    name = self.side_label(side)
                    return (
                        f"{name}未到位（偏差 {error:.1f} mm）；请按新图核对实际位置，"
                        "不要假设本批已完整执行。"
                    )
            if preview:
                self.pending_settle = expected
        if step == "close":
            for side in targets:
                if after_values[side][1] < 0.5:
                    name = self.side_label(side)
                    return f"{name}夹爪已合拢，疑似空抓"
        if step == "open":
            for side in targets:
                if after_values[side][1] < 79.5:
                    name = self.side_label(side)
                    return f"{name}夹爪未完全张开"
            for side in targets:
                self.lifted_grasp.discard(side)
                self.grasp_lost.discard(side)

    def run(self, page, steps, arm=None):
        issue = None
        if steps and self.pose_changed(page):
            issue = "读数已变化，本批未执行；返回图已更新，请直接按新图继续下一批"
        else:
            for index, step in enumerate(steps, 1):
                preview = (
                    self.duplex
                    and index == len(steps)
                    and isinstance(step, list)
                    and self.batches < MAX_BATCHES
                )
                reason = self.execute(page, step, arm, preview=preview)
                if reason and preview and self.wait_stable(page):
                    raise bench.BlockedAction("动作未稳定")
                if reason:
                    issue = f"第 {index} 步中止：{reason}。后续未执行。"
                    break
        image, capture_ms = self.capture(page)
        self.last = self.current_readings(page)
        self.mark_grasp_loss(self.lifted_grasp, self.last)
        return image, capture_ms, issue

    def capture(self, page):
        before = perf_counter()
        if self.view != "raw":
            data_url = page.evaluate("window.skydive.capture('metric')")
            prefix = "data:image/jpeg;base64,"
            if not isinstance(data_url, str) or not data_url.startswith(prefix):
                raise RuntimeError("测量视图没有返回 JPEG 数据")
            image = base64.b64decode(data_url[len(prefix) :], validate=True)
            if not image:
                raise RuntimeError("测量视图返回了空图像")
            if self.view == "compact":
                # Keep the complete calibrated projection and its aspect ratio.
                buf = io.BytesIO()
                with Image.open(io.BytesIO(image)) as frame:
                    frame.resize((870, 510), Image.Resampling.LANCZOS).save(
                        buf, format="JPEG", quality=64
                    )
                image = buf.getvalue()
        else:
            image = page.screenshot(type="jpeg", quality=bench.FRAME_QUALITY)
        capture_ms = round((perf_counter() - before) * 1000)
        return image, capture_ms

    def pose_changed(self, page):
        current = self.current_readings(page)
        self.mark_grasp_loss(self.lifted_grasp, current)
        for side, (xyz, gap) in current.items():
            if (
                side in self.pending_settle
                and math.dist(xyz, self.pending_settle[side]) > 0.5
            ):
                return True
            old_xyz, old_gap = self.last[side]
            if math.dist(xyz, old_xyz) > 0.5:
                return True
            if self.is_grasp_width(gap) != self.is_grasp_width(old_gap):
                return True
            tightening = old_gap - gap
            if abs(tightening) <= 0.5:
                continue
            # Only a lifted single-arm grasp may settle slightly between frames.
            if not (
                not self.dual
                and side in self.lifted_grasp
                and self.is_grasp_width(old_gap)
                and 0.5 < tightening <= min(1.5, old_gap * 0.03)
            ):
                return True
        return False

    def observation_info(self, current, started):
        return {
            "scene": self.scene,
            "goal": self.goal,
            "hold": self.hold,
            "view": self.view,
            "directions": DIRECTIONS["dual" if self.dual else self.view],
            "frame": current.frame,
            "frame_seq": current.sequence,
            "tool_ms": round((perf_counter() - started) * 1000),
        }

    def review_info(self, recalled, current, reason):
        return {
            "reason": reason,
            "recalled": [record.summary() for record in recalled],
            "current": current.summary(),
            "image_order": [record.frame for record in recalled] + [current.frame],
            "recalls": self.recalls,
        }

    def call(self, name, request):
        if self.pending_settle:
            raise RuntimeError("Unconfirmed move")
        start = perf_counter()
        self.stable_ms = 0.0
        steps = []
        if isinstance(request, Reset):
            self.reset(request.scene, request.goal)
        if not self.worker:
            return result("请先 reset(scene)。", error=True)
        if isinstance(request, Recall):
            if self.recalls >= MAX_RECALLS:
                return result(
                    f"本轮 recall 已达上限（{MAX_RECALLS} 次），未改变当前帧。",
                    error=True,
                )
            try:
                recalled = self.archive.resolve(request.frames)
            except ValueError as exc:
                return result(f"无法召回：{exc}。当前帧未改变。", error=True)
            current = self.archive.current
            self.recalls += 1
            info = self.observation_info(current, start)
            info.update(self.review_info(recalled, current, request.reason))
            if self.recorder:
                self.recorder.write_recall(request, info)
            return result(
                json.dumps(info, ensure_ascii=False),
                images=[record.image for record in recalled] + [current.image],
            )
        if isinstance(request, SetGoal):
            self.set_goal(request.goal)
        if isinstance(request, Act):
            current = self.archive.current
            if current is None or request.frame != current.frame:
                return result("过期帧，未执行。请先 reset 或 observe。", error=True)
            if self.dual and request.arm is None:
                return result(
                    "双臂场景必须指定 arm（left、right 或 both）。", error=True
                )
            if not self.dual and request.arm is not None:
                return result("单臂场景不要指定 arm。", error=True)
            if self.limit_trial:
                elapsed_ms = round((start - self.first_frame) * 1000)
                if self.batches >= MAX_BATCHES or elapsed_ms >= MAX_TRIAL_MS:
                    return result(
                        f"本轮已达上限（{self.batches} 批，elapsed_ms={elapsed_ms}）。本批未执行，请停止并报告结果。",
                        error=True,
                    )
            self.batches += 1
            steps = request.steps
        previous = current if isinstance(request, Act) else None
        arm = request.arm if isinstance(request, Act) else None
        image, capture_ms, issue = self.worker._call(
            lambda page: self.run(page, steps, arm)
        )
        current = self.archive.add(secrets.token_hex(8), image, tool=name, issue=issue)
        now = perf_counter()
        if isinstance(request, (Reset, SetGoal)) or self.first_frame is None:
            self.first_frame = now
            self.batches = 0
            self.recalls = 0
        info = self.observation_info(current, start)
        if isinstance(request, Reset):
            info["layout_reset"] = True
        if isinstance(request, SetGoal):
            info.update(goal_changed=True, layout_reset=False, recalls=self.recalls)
        if isinstance(request, (Reset, SetGoal)):
            info["finish_instruction"] = numeric.finish_instruction(self.hold)
        info.update(
            {
                "capture_ms": capture_ms,
                "elapsed_ms": round((now - self.first_frame) * 1000),
                "error": issue,
            }
        )
        images = [image]
        if issue and self.auto_review and previous and self.recalls < MAX_RECALLS:
            self.recalls += 1
            review = self.review_info([previous], current, "failure_review")
            info["image_order"] = review["image_order"]
            info["auto_review"] = review
            images = [previous.image, image]
        if self.limit_trial or isinstance(request, SetGoal):
            info["batches"] = self.batches
        if self.dual:
            info["arms"] = {
                side: {
                    "xyz_mm": self.last[side][0],
                    "gripper_mm": self.last[side][1],
                }
                for side in DUAL_SIDES
            }
        else:
            xyz, gap = self.last[None]
            info["xyz_mm"] = xyz
            info["gripper_mm"] = gap
        if self.recorder:
            self.recorder.write(name, request, info, image)
        return result(
            json.dumps(info, ensure_ascii=False), images=images, error=bool(issue)
        )


def dispatch(sim, method, params):
    if method == "initialize":
        version = params.get("protocolVersion")
        return {
            "protocolVersion": version if version in VERSIONS else VERSIONS[-1],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "single-arm", "version": "1.0.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = []
        for name, cls in TOOLS.items():
            schema = cls.model_json_schema()
            if name == "reset" and sim.trial_scene:
                schema["properties"]["scene"]["enum"] = [sim.trial_scene]
            tools.append(
                {"name": name, "description": cls.__doc__, "inputSchema": schema}
            )
        return {"tools": tools}
    if method != "tools/call":
        return None
    name = params.get("name")
    model = TOOLS.get(name)
    if not model:
        return result("未知工具。", error=True)
    try:
        request = model.model_validate(params.get("arguments", {}))
    except ValidationError:
        return result(
            "参数不符合工具定义，未执行。请核对场景、帧、控制臂、召回理由或增量范围。",
            error=True,
        )
    if name == "reset" and sim.trial_scene and request.scene != sim.trial_scene:
        return result("参数不符合工具定义，未执行。请核对场景。", error=True)
    try:
        return sim.call(name, request)
    except Exception as exc:
        sim.close()
        return result(f"仿真已中止 ({type(exc).__name__})，请 reset。", error=True)


def reply(sim, raw):
    response = {"jsonrpc": "2.0", "id": None}
    try:
        msg = json.loads(raw)
    except (ValueError, RecursionError):
        return dict(response, error={"code": -32700, "message": "Parse error"})
    if (
        not isinstance(msg, dict)
        or msg.get("jsonrpc") != "2.0"
        or not isinstance(msg.get("method"), str)
    ):
        return dict(response, error={"code": -32600, "message": "Invalid request"})
    if "id" not in msg:
        return None  # Notifications must never execute a tool.
    if type(msg["id"]) not in (str, int):
        return dict(response, error={"code": -32600, "message": "Invalid id"})
    response["id"] = msg["id"]
    params = msg.get("params", {})
    if not isinstance(params, dict) or not isinstance(params.get("name", ""), str):
        return dict(response, error={"code": -32602, "message": "Invalid params"})
    value = dispatch(sim, msg["method"], params)
    if value is None:
        return dict(response, error={"code": -32601, "message": "Method not found"})
    return dict(response, result=value)


def server_config(
    record_dir=None,
    ready_file=None,
    view="metric",
    limit_trial=False,
    scene=None,
    goal=None,
):
    # Playwright can live outside the virtualenv in the benchmark dependency tree.
    if view not in VIEWS:
        raise ValueError(f"unknown view: {view}")
    if scene is not None and scene not in ALL_SCENES:
        raise ValueError(f"unknown scene: {scene}")
    arguments = ["-B", str(Path(__file__).resolve()), "--view", view]
    if limit_trial:
        arguments.append("--limit-trial")
    if scene is not None:
        arguments.extend(["--scene", scene])
    if goal is not None:
        arguments.append("--goal=" + numeric.normalize_goal(goal))
    for flag, path in (("--record-dir", record_dir), ("--ready-file", ready_file)):
        if path is not None:
            arguments.extend([flag, str(Path(path).expanduser().absolute())])
    return {
        "command": sys.executable,
        "args": arguments,
        "env": {"PYTHONPATH": str(Path(playwright.__file__).resolve().parent.parent)},
    }


def serve(session, ready_file):
    for line in sys.stdin.buffer:
        answer = reply(session, line)
        if answer is None:
            continue
        print(json.dumps(answer), flush=True)
        # Only tools/list returns a tools array. Signal once, after flushing it.
        if ready_file is not None and "tools" in answer.get("result", {}):
            ready_file.touch(mode=0o600, exist_ok=False)
            ready_file = None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="Output a per-session Claude Code MCP config",
    )
    parser.add_argument(
        "--record-dir",
        type=Path,
        metavar="NEW_DIR",
        help="Create a new directory and retain accepted MCP actions, receipts and JPEGs",
    )
    parser.add_argument(
        "--ready-file", type=Path, help="Signal tool discovery to the session launcher"
    )
    parser.add_argument(
        "--view",
        choices=VIEWS,
        default="metric",
        help="Single-arm observation view (dual-arm sessions always use raw screenshots)",
    )
    parser.add_argument(
        "--scene",
        choices=ALL_SCENES,
        metavar="ID",
        help="Restrict tool discovery and reset to one scene for this session",
    )
    parser.add_argument(
        "--goal",
        type=numeric.normalize_goal,
        metavar="TEXT",
        help="Start resets with this goal while retaining the selected scene layout",
    )
    parser.add_argument(
        "--limit-trial",
        action="store_true",
        help=f"Reject new act calls after {MAX_BATCHES} batches or {MAX_TRIAL_MS} ms per reset",
    )
    args = parser.parse_args()
    record_dir = args.record_dir.expanduser() if args.record_dir else None
    ready_file = args.ready_file.expanduser() if args.ready_file else None
    if args.print_config:
        config = server_config(
            record_dir,
            ready_file,
            view=args.view,
            limit_trial=args.limit_trial,
            scene=args.scene,
            goal=args.goal,
        )
        print(json.dumps({"mcpServers": {"single_arm": config}}, indent=2))
        sys.exit(0)
    try:
        recorder = Recorder(record_dir) if record_dir else None
    except OSError as exc:
        print(f"无法创建记录目录 {record_dir}: {exc}", file=sys.stderr)
        sys.exit(2)
    bench.VIEWPORT.update(width=1280, height=828)
    with TemporaryDirectory(prefix="single-arm-") as directory:
        session = Simulator(
            Path(directory),
            recorder,
            view=args.view,
            limit_trial=args.limit_trial,
            trial_scene=args.scene,
            initial_goal=args.goal,
        )
        try:
            serve(session, ready_file)
        finally:
            session.close()
