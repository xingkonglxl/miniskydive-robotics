#!/usr/bin/env python3
"""Build the offline MiniSkydive incremental-control benchmark report.

Reads the recorded runs in ``tcp-runs/``, validates the expected evidence, and
inlines all screenshots into one portable HTML file.  The script uses only the
Python standard library; Pillow and Playwright are not needed to build it.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from report_utils import (
    capture_lag_ms_by_step,
    median_or_none,
    model_family,
    require,
    read_json,
    script_json,
)


BASE = Path(__file__).resolve().parent
DEFAULT_RUNS = BASE / "tcp-runs"
DEFAULT_TEMPLATE = BASE / "tcp_report_template.html"
DEFAULT_OUTPUT = BASE / "tcp_report.html"
CST = timezone(timedelta(hours=8))

MAIN_RUNS = (
    "xyz-1",
    "xyz-2",
    "xyz-group",
    "xyz-group-2",
    "drag-1",
    "drag-2",
    "click-1",
    "click-2",
)

MODE_LABEL = {"numeric": "基座 XYZ 增量", "axis": "拖拽", "button": "点按"}
MODE_SHORT = {"numeric": "增量", "axis": "拖拽", "button": "点按"}
MODE_TONE = {"numeric": "blue", "axis": "amber", "button": "violet"}

GROUPS = {
    "xyz-1": ("first", "并发首轮", "blue"),
    "drag-1": ("first", "并发首轮", "blue"),
    "click-1": ("first", "并发首轮", "blue"),
    "xyz-2": ("solo", "单独复跑", "teal"),
    "drag-2": ("solo", "单独复跑", "teal"),
    "xyz-group": ("group", "单独运行", "amber"),
    "xyz-group-2": ("rerun", "并发复跑", "violet"),
    "click-2": ("rerun", "并发复跑", "violet"),
    "xyz-target": ("target", "追加补测", "violet"),
}

LANE_DETAILS = {
    "first": (
        "并发首轮 · 15 秒内先后启动",
        "xyz-1、drag-1、click-1 在约 15 秒内先后启动，运行区间重叠，各自使用独立无头 Chrome。并发可能与本机资源、网络或模型路由互相影响，这组只提供样本，不是严格隔离的并行对照。",
    ),
    "solo": (
        "单独复跑 · 两轮依次运行",
        "xyz-2 先跑完，drag-2 随后启动；两轮没有在时间上重叠。它们用于观察同模式复跑波动，但仍受模型服务与路线本身影响。",
    ),
    "group": (
        "分组提示 · 单独运行一轮",
        "xyz-group 单独运行。“分组”指把点击、输入、回车放在模型的一次回复中，每轮最多移动一次，移动后看图，夹爪分开操作。之后的 xyz-group-2 才与点按并发。",
    ),
    "rerun": (
        "并发复跑 · 相隔约 17 秒叠加",
        "click-2 先启动，xyz-group-2 相隔约 16.5 秒后启动，两轮运行区间重叠。控制方式与提示文本不同，兼有并发影响，因此适合看实际表现与省在何处，不适合单独归因某一行提示。",
    ),
}

RUN_CONFIG: dict[str, dict[str, Any]] = {
    "xyz-1": {
        "mode": "numeric",
        "prompt": "普通数值提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (3, "下探到碗沿"),
            (7, "闭合夹爪"),
            (10, "提起黑碗"),
            (13, "平移到盘区"),
            (16, "落盘并校正"),
            (20, "张开夹爪"),
            (23, "抬离完成"),
        ],
        "path": [
            "0 0 -150",
            "0 0 -42",
            "闭合",
            "0 0 95",
            "20 205 0",
            "48 0 -65",
            "0 0 -20",
            "张开",
            "0 0 100",
            "done",
        ],
        "note": "语义上是 7 次向量、2 次夹爪和 1 次 done；实际日志 24 条（含输入框 click/type），组织进 10 次模型决策，成功控件执行累计约 5.4 秒。",
    },
    "xyz-2": {
        "mode": "numeric",
        "prompt": "普通数值提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (3, "下探 155 mm"),
            (6, "闭合夹爪"),
            (9, "提起黑碗"),
            (11, "横向移到盘区"),
            (13, "下降校正"),
            (16, "张开夹爪"),
            (19, "抬离完成"),
        ],
        "path": [
            "0 0 -155",
            "0 0 -36",
            "闭合",
            "0 0 95",
            "0 210 0",
            "75 0 -65",
            "4 -12 -17",
            "张开",
            "0 0 100",
            "done",
        ],
        "note": "路线与 xyz-1 相同量级，但模型把多步动作拆成更多单独决策，且触发 2 次复核（累计 14.6 秒），总时长翻到 121.0 秒。",
    },
    "xyz-group": {
        "mode": "numeric",
        "prompt": "分组提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (3, "首次下探"),
            (7, "闭合夹爪"),
            (10, "提起黑碗"),
            (13, "横向平移"),
            (16, "向盘心下落"),
            (23, "张开夹爪"),
            (26, "抬离完成"),
        ],
        "path": [
            "0 0 -150",
            "0 0 -46",
            "闭合",
            "0 0 100",
            "0 200 0",
            "85 5 -65",
            "-23 0 -22",
            "10 0 -5",
            "张开",
            "0 0 100",
            "done",
        ],
        "note": "单独运行，11 次决策产生 27 条动作记录；本轮首段中位 5.72 秒、复核 4.98 秒，总耗时 72.9 秒。",
    },
    "xyz-group-2": {
        "mode": "numeric",
        "prompt": "分组提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (3, "首次下探"),
            (7, "闭合夹爪"),
            (10, "提起黑碗"),
            (13, "横向平移"),
            (16, "向盘心下落"),
            (19, "继续校正位置"),
            (23, "张开夹爪"),
            (26, "抬离完成"),
        ],
        "path": [
            "0 0 -140",
            "0 0 -54",
            "闭合",
            "0 0 110",
            "30 215 0",
            "22 -10 -80",
            "20 -12 -14",
            "-5 10 -6",
            "张开",
            "0 0 110",
            "done",
        ],
        "note": "与 xyz-group 同样是 11 次决策、27 条动作日志、1 次复核，但模型响应更快，总时长少了 13.4 秒；这直接说明单轮结果会随服务延迟波动。",
    },
    "drag-1": {
        "mode": "axis",
        "prompt": "拖拽提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (1, "拖拽下探"),
            (2, "闭合夹爪"),
            (3, "拖拽提起"),
            (4, "拖拽横移"),
            (10, "张开夹爪"),
            (11, "拖拽抬离"),
        ],
        "path": [
            "拖拽下探",
            "闭合",
            "拖拽上提",
            "拖拽横移",
            "低位拖拽修正 ×5",
            "张开",
            "拖拽抬离",
            "done",
        ],
        "note": "12 次决策；9 次拖拽和 2 次夹爪操作合计约 29.5 秒，单次最长约 4.4 秒。",
    },
    "drag-2": {
        "mode": "axis",
        "prompt": "拖拽提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开；但末次复核返回非 JSON，运行时以 paused 停止。",
        "paused_detail": "第 12 个决策触发复核时，返回文本为 recall_history seq 20-25（非 JSON），运行时将其记为 invalid reflection JSON 并停止。",
        "stages": [
            (2, "有效拖拽下探"),
            (3, "闭合夹爪"),
            (4, "拖拽提起"),
            (5, "拖拽横移"),
            (9, "张开夹爪"),
            (10, "拖拽抬离"),
        ],
        "path": [
            "越界拖拽被拦截",
            "拖拽下探",
            "闭合",
            "拖拽上提",
            "拖拽横移",
            "低位修正 ×3",
            "张开",
            "拖拽抬离",
            "done → 复核失败",
        ],
        "note": "实际放置完成，但首次拖拽越界被拒绝，随后第二次复核非 JSON；视觉达成与流程完成必须分开报告。",
    },
    "click-1": {
        "mode": "button",
        "prompt": "点按提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开；终态 TCP 高度 62.3 mm，低于其余轮次。",
        "stages": [
            (1, "选择 50 mm 步长"),
            (8, "闭合夹爪"),
            (10, "Z+ 提起"),
            (15, "Y+ 移向白盘"),
            (20, "张开夹爪"),
            (21, "Z+ 抬离"),
        ],
        "path": [
            "50 mm: Z- ×3",
            "20 mm: Z- ×2",
            "闭合",
            "50 mm: Z+",
            "Y+ ×3",
            "X+",
            "Y+",
            "20 mm: X+",
            "Z- ×2",
            "张开",
            "20 mm: Z+",
            "done",
        ],
        "note": "23 次模型决策累计 111.4 秒；5 次复核累计 37.8 秒，是第二大耗时项（占 23.6%）。放碗后最后一次抬升沿用 20 mm 步长。",
    },
    "click-2": {
        "mode": "button",
        "prompt": "点按提示",
        "visual": "终图显示黑碗位于白盘内，夹爪 80 mm 张开并抬离；模型自报 done，运行时 completed。",
        "stages": [
            (1, "选择 50 mm 步长"),
            (9, "闭合夹爪"),
            (11, "Z+ 提起"),
            (17, "X+ 微调"),
            (24, "张开夹爪"),
            (26, "Z+ 抬离"),
        ],
        "path": [
            "50 mm: Z-",
            "非左键拦截",
            "Z- ×2",
            "20 mm: Z- ×2",
            "闭合",
            "50 mm: Z+",
            "Y+ ×2",
            "非左键拦截",
            "Y+ ×2",
            "X+",
            "20 mm: X+",
            "非左键拦截",
            "Z-",
            "非左键拦截",
            "Z-",
            "张开",
            "50 mm: Z+",
            "done",
        ],
        "note": "27 次决策、4 次非左键参数被网页策略拦截；总时长 140.2 秒，但比 click-1 少 20.3 秒，说明首轮并发/模型波动不能忽略。",
    },
    "xyz-target": {
        "mode": "numeric",
        "display_mode": "target",
        "mode_label": "基座 XYZ 目标",
        "mode_short": "目标",
        "tone": "violet",
        "prompt": "目标绝对坐标补测",
        "visual": "终图显示“目标”模式与 530.00 / 205.00 / 110.00 mm，黑碗位于白盘内，夹爪 80 mm 张开。",
        "stages": [
            (3, "目标 z=90 下探"),
            (10, "目标 z=115 提起"),
            (14, "目标 475 200 48"),
            (20, "目标 530 205 32"),
            (24, "目标 530 205 110"),
        ],
        "path": [
            "切到目标",
            "目标 448 0 90",
            "目标 448 0 25",
            "非左键拦截",
            "闭合",
            "目标 448 0 115",
            "目标 475 200 115",
            "目标 475 200 48",
            "目标 525 205 48",
            "目标 505 205 32",
            "目标 530 205 32",
            "张开",
            "目标 530 205 110",
            "done",
        ],
        "note": "只发送基座系绝对目标坐标；输入框由增量切到目标并随状态回填，1 次非左键点击被拦截，其余 9 次目标移动全部成功。",
    },
}


def h(value: Any) -> str:
    return html.escape(str(value), quote=True)


def number_range(values: list[float], digits: int = 1, unit: str = "") -> str:
    lo, hi = min(values), max(values)
    if abs(hi - lo) < 0.05 * (10**-digits):
        return f"{lo:.{digits}f}{unit}"
    return f"{lo:.{digits}f}–{hi:.{digits}f}{unit}"


def control_ids(action: dict[str, Any]) -> set[str]:
    target = action.get("target") or {}
    return {str(target.get("id") or ""), str(target.get("text") or "")}


def enriched_action(action: dict[str, Any]) -> dict[str, Any]:
    """Normalize an action-log row for the visible action ledger."""
    verb = str(action.get("verb") or "")
    args = action.get("args") or {}
    if verb == "click":
        command = f"click ({args.get('x')}, {args.get('y')})"
        if args.get("button"):
            command += f" · button={args['button']}"
    elif verb == "type":
        command = f'type "{args.get("text", "")}"'
    elif verb == "press":
        keys = args.get("keys") or []
        command = "press " + "+".join(str(k).capitalize() for k in keys)
    elif verb == "drag":
        command = f"drag ({args.get('x1')}, {args.get('y1')}) → ({args.get('x2')}, {args.get('y2')})"
    elif verb == "done":
        command = 'done "' + str(args.get("text") or "") + '"'
    elif verb == "wait":
        command = f"wait {args.get('ms', 0)}"
    else:
        command = verb + ((" " + json.dumps(args, ensure_ascii=False)) if args else "")

    target = action.get("target") or {}
    if target:
        bits = []
        if target.get("kind"):
            bits.append(str(target["kind"]))
        if target.get("id"):
            bits.append("#" + str(target["id"]))
        if target.get("text") and target.get("kind") != "input":
            bits.append(str(target["text"]))
        elif target.get("text") and target.get("id") == "tcpVector":
            bits.append("基座坐标输入框")
        target_text = " · ".join(bits) or "—"
    else:
        target_text = "未命中 / 被策略拦截" if not action.get("ok") else "—"

    state = action.get("after_state") or {}
    pos = (state.get("tcp") or {}).get("positionMm") or []
    grip = state.get("gripperMm")
    state_text = "—"
    if len(pos) == 3:
        state_text = f"TCP ({pos[0]:.1f}, {pos[1]:.1f}, {pos[2]:.1f}) mm"
        if grip is not None:
            state_text += f" · 夹爪 {float(grip):.0f} mm"
    return {
        "command": command,
        "target": target_text,
        "ok": bool(action.get("ok")),
        "error": action.get("error"),
        "state": state_text,
    }


def measured_gripper(state: dict[str, Any], name: str, phase: str) -> float:
    require("gripperMm" in state, f"Missing gripperMm in {name} {phase} state")
    value = state["gripperMm"]
    invalid = f"Invalid gripperMm in {name} {phase} state"
    require(not isinstance(value, bool), invalid)
    try:
        measured = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid benchmark evidence: {invalid}") from exc
    require(math.isfinite(measured), invalid)
    return measured


def load_run(run_dir: Path, name: str, config: dict[str, Any]) -> dict[str, Any]:
    path = run_dir / name
    case_path = path / "case.json"
    if not case_path.is_file():
        raise FileNotFoundError(f"Missing completed case: {case_path}")
    case = read_json(case_path)
    require(model_family(case) == "GPT", name)
    require(case["effort"] == "low", (name, case["effort"]))
    require(case["control"] == config["mode"], (name, case["control"], config["mode"]))
    require(case["page_setup"]["scene"]["sceneId"] == "spatial03", name)
    require(case["page_setup"]["viewport"] == {"width": 1280, "height": 828}, name)

    fast_calls = case.get("fast_calls") or []
    reflection_calls = case.get("reflection_calls") or []
    require(fast_calls, f"No fast calls in {name}")
    provider_ttfts: list[float] = []
    for call in fast_calls:
        value = call.get("provider_ttft_ms")
        if value is None:
            raise ValueError(f"Missing provider_ttft_ms in {name}")
        provider_ttfts.append(float(value))

    log_path = path / "action_log.jsonl"
    actions = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    require(actions, f"No action log in {name}")
    successful_controls = [
        a for a in actions if a.get("ok") and a.get("verb") != "done"
    ]
    failed_controls = [a for a in actions if not a.get("ok")]
    grip_actions = [
        a
        for a in successful_controls
        if control_ids(a) & {"padClose", "padOpen", "closeGrip", "openGrip"}
    ]
    vector_actions = [
        a
        for a in successful_controls
        if a.get("verb") == "press"
        and "enter" in [str(k).lower() for k in (a.get("args") or {}).get("keys", [])]
    ]
    drag_actions = [a for a in successful_controls if a.get("verb") == "drag"]
    axis_clicks = [
        a
        for a in successful_controls
        if a.get("verb") == "click"
        and (control_ids(a) & {"X+", "X-", "Y+", "Y-", "Z+", "Z-"})
    ]
    step_clicks = [
        a
        for a in successful_controls
        if a.get("verb") == "click" and any("步长" in label for label in control_ids(a))
    ]
    target_mode_clicks = [
        a
        for a in successful_controls
        if control_ids(a) & {"tcpTarget", "目标", "输入基座系目标坐标"}
    ]

    mode = config["mode"]
    if mode == "numeric":
        semantic = f"{len(vector_actions)} 次向量移动 + {len(grip_actions)} 次夹爪"
        if target_mode_clicks:
            semantic += f" + {len(target_mode_clicks)} 次模式切换"
    elif mode == "axis":
        semantic = f"{len(drag_actions)} 次拖拽 + {len(grip_actions)} 次夹爪"
        require(len(successful_controls) == len(drag_actions) + len(grip_actions), name)
    else:
        semantic = f"{len(axis_clicks)} 次轴点按 + {len(grip_actions)} 次夹爪 + {len(step_clicks)} 次步长选择"
        require(
            len(successful_controls)
            == len(axis_clicks) + len(grip_actions) + len(step_clicks),
            name,
        )

    duration_s = float(case["duration_s"])
    model_elapsed_s = sum(float(c["elapsed_ms"]) for c in fast_calls) / 1000.0
    review_elapsed_s = sum(float(c["elapsed_ms"]) for c in reflection_calls) / 1000.0
    ui_elapsed_s = (
        sum(float(a.get("elapsed_ms") or 0) for a in successful_controls) / 1000.0
    )
    other_s = max(0.0, duration_s - model_elapsed_s - review_elapsed_s - ui_elapsed_s)
    capture_lags = capture_lag_ms_by_step(case["events"])
    capture_median_ms = median_or_none(capture_lags.values())

    started = datetime.fromisoformat(case["started_at"]).astimezone(CST)
    ended = datetime.fromisoformat(case["ended_at"]).astimezone(CST)
    initial_state = case["initial"]["state"]
    final_state = case["final"]["state"]
    group_key, group_label, group_tone = GROUPS[name]
    initial_tcp = list(initial_state["tcp"]["positionMm"])
    final_tcp = list(final_state["tcp"]["positionMm"])

    return {
        "id": name,
        "mode": mode,
        "display_mode": config.get("display_mode", mode),
        "mode_label": config.get("mode_label", MODE_LABEL[mode]),
        "mode_short": config.get("mode_short", MODE_SHORT[mode]),
        "tone": config.get("tone", MODE_TONE[mode]),
        "group_key": group_key,
        "group": group_label,
        "group_tone": group_tone,
        "prompt": config["prompt"],
        "visual": config["visual"],
        "paused_detail": config.get("paused_detail", ""),
        "note": config["note"],
        "stages_config": config["stages"],
        "path": config["path"],
        "duration_s": duration_s,
        "started": started,
        "ended": ended,
        "decisions": len(fast_calls),
        "reviews": len(reflection_calls),
        "ttft_median_s": median_or_none(provider_ttfts) / 1000.0,
        "model_elapsed_s": model_elapsed_s,
        "review_elapsed_s": review_elapsed_s,
        "ui_elapsed_s": ui_elapsed_s,
        "other_s": other_s,
        "max_ui_action_s": max(
            (float(a.get("elapsed_ms") or 0) for a in successful_controls), default=0.0
        )
        / 1000.0,
        "capture_median_ms": capture_median_ms,
        "capture_count": len(capture_lags),
        "actions": actions,
        "action_records": len(actions),
        "success_controls": len(successful_controls),
        "failed_controls": len(failed_controls),
        "semantic": semantic,
        "vector_moves": len(vector_actions),
        "drag_moves": len(drag_actions),
        "grips": len(grip_actions),
        "runtime_status": case["runtime_result"]["status"],
        "model_done": bool(case.get("model_reported_done")),
        "initial_tcp": initial_tcp,
        "final_tcp": final_tcp,
        "delta_tcp": [final_tcp[i] - initial_tcp[i] for i in range(3)],
        "initial_grip": measured_gripper(initial_state, name, "initial"),
        "final_grip": measured_gripper(final_state, name, "final"),
        "fast_calls": fast_calls,
        "steps": case.get("steps") or [],
        "model_input": case["model_input"],
    }


def collect_assets(run_dir: Path, row: dict[str, Any], assets: dict[str, str]) -> None:
    name = row["id"]
    root = run_dir / name
    stage_rows: list[dict[str, Any]] = []

    def add_stage(tag: str, rel_path: str, label: str, note: str, caption: str) -> None:
        file_path = root / rel_path
        require(file_path.is_file(), f"Missing screenshot: {file_path}")
        size = file_path.stat().st_size
        require(
            size > 20_000, f"Suspiciously small screenshot ({size} bytes): {file_path}"
        )
        asset_id = f"{name}__{tag}"
        assets[asset_id] = "data:image/jpeg;base64," + base64.b64encode(
            file_path.read_bytes()
        ).decode("ascii")
        stage_rows.append(
            {
                "asset": asset_id,
                "label": label,
                "note": note,
                "title": f"{name} · {label}",
                "caption": f"{name} · {label} · {caption}（完整 1280×828 主视角 / 腕视角原图）",
            }
        )

    add_stage(
        "initial",
        "initial.jpg",
        "初始画面",
        "任务开始前",
        "黑碗位于桌面中央，白盘位于右侧，夹爪张开",
    )
    for index, label in row["stages_config"]:
        action = next(
            (a for a in row["actions"] if int(a["index"]) == int(index)), None
        )
        require(action is not None, f"Stage action {index} missing in {name}")
        after = action.get("after_state") or {}
        grip = after.get("gripperMm")
        caption = label
        if grip is not None:
            caption += f" · 夹爪 {float(grip):.0f} mm"
        add_stage(
            f"a{int(index):02d}",
            f"action_frames/action_{int(index):02d}.jpg",
            f"动作 {int(index):02d} · {label}",
            "关键阶段",
            caption,
        )
    add_stage("final", "final.jpg", "最终画面", "停止后截图", row["visual"])
    row["assets"] = stage_rows


def render_gallery(row: dict[str, Any]) -> str:
    name = h(row["id"])
    buttons = []
    for i, stage in enumerate(row["assets"]):
        buttons.append(
            f'<button class="stage-btn" type="button" data-index="{i}" data-asset="{h(stage["asset"])}" '
            f'data-title="{h(stage["title"])}" data-caption="{h(stage["caption"])}" aria-pressed="{"true" if i == 0 else "false"}">'
            f'<span class="stage-thumb" aria-hidden="true"></span>'
            f'<span class="stage-text"><b>{h(stage["label"])}</b><small>{h(stage["note"])}</small></span></button>'
        )
    first = row["assets"][0]
    return f'''<div class="evidence run-gallery" data-gallery="{name}">
      <div class="evidence-head"><h4>起止与关键阶段截图</h4><span>完整 1280×828 · 主视角 / 腕视角 · 点击放大</span></div>
      <button class="main-shot" type="button" aria-label="放大 {name} 当前截图">
        <img class="gallery-view" width="1280" height="828" alt="{h(first["title"])}">
        <span class="zoom-pill">点击放大 ↗</span>
      </button>
      <div class="shot-caption gallery-caption">{h(first["caption"])}</div>
      <div class="stage-strip" aria-label="{name} 截图阶段">{"".join(buttons)}</div>
    </div>'''


def render_action_table(row: dict[str, Any]) -> str:
    body = []
    for action in row["actions"]:
        shown = enriched_action(action)
        if shown["ok"]:
            ok = '<span class="pill green">成功</span>'
        else:
            ok = f'<span class="pill red">拦截</span><span class="sub">{h(shown["error"] or "failed")}</span>'
        body.append(
            f'<tr><td data-label="动作"><strong>动作 {int(action["index"]):02d}</strong></td>'
            f'<td data-label="指令"><code>{h(shown["command"])}</code></td>'
            f'<td data-label="控件与结果">{ok}<span class="sub">{h(shown["target"])}</span></td>'
            f'<td data-label="执行后状态">{h(shown["state"])}</td></tr>'
        )
    return f"""<div class="table-scroll"><table class="detail-table responsive-table action-table">
      <thead><tr><th>动作</th><th>归一化指令</th><th>控件与结果</th><th>执行后状态</th></tr></thead>
      <tbody>{"".join(body)}</tbody>
    </table></div>"""


def compact_model_raw(raw: str, limit: int = 210) -> str:
    text = raw.strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return h(text).replace("\n", "<br>")


def render_step_table(row: dict[str, Any]) -> str:
    fast = row["fast_calls"]
    body = []
    for step, call in zip(row["steps"], fast, strict=True):
        reflection = step.get("reflection") or {}
        reflection_text = (
            f"{float(reflection.get('elapsed_ms', 0)):.0f} ms" if reflection else "—"
        )
        body.append(
            f'<tr><td data-label="决策步"><strong>步骤 {int(step["step"]):02d}</strong></td>'
            f'<td data-label="模型输出">{compact_model_raw(str(step.get("model_raw") or ""))}</td>'
            f'<td data-label="请求首段">{float(call.get("provider_ttft_ms") or 0):.0f} ms</td>'
            f'<td data-label="决策耗时">{float(call.get("elapsed_ms") or 0):.0f} ms</td>'
            f'<td data-label="复核">{reflection_text}</td>'
            f'<td data-label="动作数">{len(step.get("actions") or [])}</td></tr>'
        )
    return f"""<div class="table-scroll"><table class="detail-table responsive-table step-table">
      <thead><tr><th>决策步</th><th>模型输出（截断显示）</th><th>请求首段</th><th>决策耗时</th><th>复核</th><th>动作数</th></tr></thead>
      <tbody>{"".join(body)}</tbody>
    </table></div>"""


def render_run_card(row: dict[str, Any], *, number: int | None = None) -> str:
    name = h(row["id"])
    group_tone = row["group_tone"]
    runtime_ok = row["runtime_status"] == "completed"
    runtime_pill = (
        '<span class="pill green">运行时 completed</span>'
        if runtime_ok
        else '<span class="pill red">运行时 paused</span>'
    )
    done_pill = '<span class="pill green">模型自报 done</span>'
    failed_pill = (
        f'<span class="pill red">拦截 {row["failed_controls"]} 次</span>'
        if row["failed_controls"]
        else ""
    )
    stages_html = render_gallery(row)
    actions_html = render_action_table(row)
    steps_html = render_step_table(row)
    path_html = '<span class="arrow">→</span>'.join(
        f'<span class="step">{h(s)}</span>' for s in row["path"]
    )
    delta = row["delta_tcp"]
    delta_text = f"ΔX {delta[0]:+.1f} · ΔY {delta[1]:+.1f} · ΔZ {delta[2]:+.1f} mm"
    capture = f"{row['capture_median_ms']:.1f} ms"
    extra_note = (
        f'<p class="hint">{h(row["paused_detail"])}</p>' if row["paused_detail"] else ""
    )
    title_prefix = "补测" if number is None else f"{number:02d}"
    return f"""<article class="run-card control-{row["display_mode"]}" id="run-{name}">
      <header class="run-head">
        <div>
          <div class="run-kicker"><span class="pill {group_tone}">{h(row["group"])}</span><span class="pill">{h(row["prompt"])}</span><span class="pill {row["tone"]}">{h(row["mode_label"])}</span></div>
          <h3>{title_prefix} · {name} <small>{h(row["note"])}</small></h3>
          <div class="status-row">{runtime_pill}{done_pill}<span class="pill">终图核验：黑碗入盘</span>{failed_pill}</div>
        </div>
        <div class="run-duration"><b>{row["duration_s"]:.1f}<small style="font-size:16px;letter-spacing:0"> s</small></b><span>{row["started"]:%H:%M:%S}–{row["ended"]:%H:%M:%S} · 北京时间</span></div>
      </header>
      <div class="visual-note"><b>终点状态</b><span>{h(row["visual"])}{extra_note}</span></div>
      <div class="metric-grid">
        <div class="metric"><b>{row["decisions"]}</b><span>决策请求</span></div>
        <div class="metric"><b>{row["reviews"]}</b><span>复核请求 · 累计 {row["review_elapsed_s"]:.1f} s</span></div>
        <div class="metric"><b>{row["action_records"]} <small style="font-size:12px;font-weight:500;color:var(--muted)">/ {row["success_controls"]}</small></b><span>动作记录 / 有效控件</span></div>
        <div class="metric"><b>{row["ttft_median_s"]:.2f} s</b><span>首段中位 · provider_ttft_ms</span></div>
        <div class="metric"><b>{row["ui_elapsed_s"]:.1f} s</b><span>成功控件执行 · 单次最长 {row["max_ui_action_s"]:.2f} s</span></div>
        <div class="metric"><b>{capture}</b><span>回执 → 后帧中位 · {row["capture_count"]} 步 · 含稳定与归档</span></div>
      </div>
      <div class="split-grid">
        <div class="subcard"><h4>语义动作轨迹（从 action_log 归并）</h4><div class="path-flow">{path_html}</div><p class="hint">有效控件共 {row["success_controls"]} 次：{h(row["semantic"])}。</p></div>
        <div class="subcard"><h4>起止位姿与夹爪</h4><div class="state-list">
          <div class="state-item"><span>初始 TCP（基座系）</span><b>{row["initial_tcp"][0]:.1f}, {row["initial_tcp"][1]:.1f}, {row["initial_tcp"][2]:.1f} mm</b></div>
          <div class="state-item"><span>终态 TCP（基座系）</span><b>{row["final_tcp"][0]:.1f}, {row["final_tcp"][1]:.1f}, {row["final_tcp"][2]:.1f} mm</b></div>
          <div class="state-item"><span>净位移</span><b>{h(delta_text)}</b></div>
          <div class="state-item"><span>夹爪开度</span><b>{row["initial_grip"]:.0f} → {row["final_grip"]:.0f} mm</b></div>
        </div></div>
      </div>
      {stages_html}
      <details><summary><span>逐条动作日志 · {row["action_records"]} 条（含 done / 拦截）</span><span class="pill">action_log.jsonl</span></summary><div>{actions_html}</div></details>
      <details><summary><span>逐决策请求 · {row["decisions"]} 次（首段均取 provider_ttft_ms）</span><span class="pill">模型输出 / 时间</span></summary><div>{steps_html}</div></details>
    </article>"""


def render_verdicts(rows: list[dict[str, Any]]) -> str:
    numeric = [r for r in rows if r["mode"] == "numeric"]
    drag = [r for r in rows if r["mode"] == "axis"]
    click = [r for r in rows if r["mode"] == "button"]
    numeric_d = [r["duration_s"] for r in numeric]
    click_d = [r["duration_s"] for r in click]
    drag_d = [r["duration_s"] for r in drag]
    numeric_dec = [r["decisions"] for r in numeric]
    click_dec = [r["decisions"] for r in click]
    ttfts = [r["ttft_median_s"] for r in rows]
    num_share = [
        100 * (r["model_elapsed_s"] + r["review_elapsed_s"]) / r["duration_s"]
        for r in numeric
    ]
    completed = sum(r["runtime_status"] == "completed" for r in rows)
    cards = [
        (
            f"{len(rows)} 轮主对照 · 结果与流程",
            f"{len(rows)} 张终图均可见黑碗进入白盘；流程为 {completed}/{len(rows)} completed",
            "模型均自报 done。drag-2 画面已放好，但末次复核回传非 JSON，运行时停在 paused；click-1 虽 completed，终态 TCP 高度 62.3 mm，明显低于其他轮次。",
        ),
        (
            "速度样本",
            f"增量 {len(numeric)} 轮 {number_range(numeric_d, 1, ' s')}，点按 {len(click)} 轮 {number_range(click_d, 1, ' s')}",
            f"本次样本里增量决策为 {number_range(numeric_dec, 0)} 次，点按为 {number_range(click_dec, 0)} 次；但两轮拖拽 {number_range(drag_d, 1, ' s')}，而 xyz-2 本身就到 {max(numeric_d):.1f} 秒。条件不同且每类仅 1–4 轮，不能写成固定倍率。",
        ),
        (
            "真正瓶颈",
            f"模型首段中位 {number_range(ttfts, 2, ' s')}，决策与复核常占 8–9 成",
            f"增量轮里模型决策加复核占总墙钟 {min(num_share):.1f}%–{max(num_share):.1f}%。合并指令可省去一次请求的首段等待；实际能省多少，取决于路线、模型响应和复核。",
        ),
    ]
    return (
        '<div class="verdict-grid">'
        + "".join(
            f'<div class="verdict"><div class="tag">{h(tag)}</div><h3>{h(title)}</h3><p>{h(body)}</p></div>'
            for tag, title, body in cards
        )
        + "</div>"
    )


def render_hero_stats(rows: list[dict[str, Any]]) -> str:
    numeric = [r for r in rows if r["mode"] == "numeric"]
    drag = [r for r in rows if r["mode"] == "axis"]
    click = [r for r in rows if r["mode"] == "button"]
    ttfts = [r["ttft_median_s"] for r in rows]
    completed = sum(r["runtime_status"] == "completed" for r in rows)
    items = [
        (
            f"{len(rows)}",
            f"主对照轮次 · {len(numeric)} 增量 / {len(drag)} 拖拽 / {len(click)} 点按",
        ),
        (
            number_range([r["duration_s"] for r in numeric], 1, " s"),
            f"增量 {len(numeric)} 轮总耗时区间",
        ),
        (
            number_range([r["decisions"] for r in numeric], 0),
            f"增量决策 · {len(numeric)} 轮（点按为 {number_range([r['decisions'] for r in click], 0)} 次）",
        ),
        (
            number_range(ttfts, 2, " s"),
            f"首段中位 · 主对照 {completed}/{len(rows)} 运行时 completed",
        ),
    ]
    return "".join(
        f'<div class="hero-stat"><b>{h(value)}</b><span>{h(label)}</span></div>'
        for value, label in items
    )


def render_group_lanes(rows: list[dict[str, Any]]) -> str:
    lanes = []
    for group_key, (title, desc) in LANE_DETAILS.items():
        group_rows = sorted(
            (r for r in rows if r["group_key"] == group_key), key=lambda r: r["started"]
        )
        require(group_rows, f"Missing lane rows for {group_key}")
        tone = group_rows[0]["group_tone"]
        start = min(r["started"] for r in group_rows)
        end = max(r["ended"] for r in group_rows)
        pills = "".join(
            f'<a class="pill {tone}" href="#run-{h(r["id"])}">{h(r["id"])} · {r["duration_s"]:.1f} s</a>'
            for r in group_rows
        )
        lanes.append(
            f'<div class="lane" style="--lane:var(--{tone})">'
            f'<div class="lane-head"><h3>{h(title)}</h3><span class="lane-time">{start:%H:%M:%S}–{end:%H:%M:%S}</span></div>'
            f'<div class="lane-runs">{pills}</div><p>{h(desc)}</p></div>'
        )
    return "".join(lanes)


def render_prompt_blocks(rows: list[dict[str, Any]]) -> str:
    representatives = [
        (
            "普通数值提示",
            [
                r
                for r in rows
                if r["mode"] == "numeric" and r["prompt"] == "普通数值提示"
            ],
            "允许在同一轮输出 click/type/Enter，但没有强制绑定；输入框已聚焦且为空时可省略 click。",
        ),
        (
            "分组数值提示",
            [r for r in rows if r["mode"] == "numeric" and r["prompt"] == "分组提示"],
            "额外要求“每轮平移一次输出三条、移动后重新看图、夹爪分开执行”。",
        ),
        (
            "拖拽提示",
            [r for r in rows if r["mode"] == "axis"],
            "只允许沿彩色轴/圆环拖拽与夹爪按钮，不能使用数值输入框。",
        ),
        (
            "点按提示",
            [r for r in rows if r["mode"] == "button"],
            "先选步长，再点击轴加/减按钮；不能拖拽，也不切换模式。",
        ),
    ]
    cards = []
    for title, group, summary in representatives:
        require(group, title)
        prompts = {r["model_input"] for r in group}
        require(len(prompts) == 1, f"Prompt mismatch inside {title}")
        ids = " / ".join(r["id"] for r in group)
        prompt = group[0]["model_input"]
        cards.append(
            f'<div class="prompt-card"><h3>{h(title)} <span class="sub" style="display:inline;font-size:11px">({h(ids)})</span></h3>'
            f'<p>{h(summary)}</p><details><summary><span>查看本轮实际任务文字</span><span class="pill">prompt</span></summary>'
            f'<div><pre class="prompt">{h(prompt)}</pre></div></details></div>'
        )
    return "".join(cards)


def render_mode_cards(rows: list[dict[str, Any]]) -> str:
    max_duration = max(r["duration_s"] for r in rows)
    descriptions = {
        "numeric": "一次提交同时修改 X/Y/Z，单位为毫米。输入框已聚焦时，可直接输入并回车。4 轮均比两次点按少决策，其中 3 轮比两次拖拽耗时短。",
        "axis": "沿屏幕上的彩色轴拖拽，位移取决于鼠标方向和距离。两轮各有 12 次模型决策；执行控件累计约 28–30 秒。",
        "button": "选择步长后逐轴点按 X/Y/Z 加减按钮。两轮都有 15 次有效轴向点按，分别用了 23、27 次模型决策。",
    }
    cards = []
    for mode in ("numeric", "axis", "button"):
        group = [r for r in rows if r["mode"] == mode]
        items = []
        for r in group:
            pct = 100 * r["duration_s"] / max_duration
            status = r["runtime_status"]
            items.append(
                f'<div class="mode-run"><div class="mode-run-top"><a href="#run-{h(r["id"])}">{h(r["id"])}</a>'
                f'<span><span class="pill {r["tone"]}">{h(r["group"])}</span> <b>{r["duration_s"]:.1f} s</b></span></div>'
                f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.2f}%"></div></div>'
                f'<div class="mode-run-meta"><span>决策 {r["decisions"]}</span><span>复核 {r["reviews"]}</span>'
                f"<span>动作 {r['action_records']}/{r['success_controls']}</span><span>首段 {r['ttft_median_s']:.2f} s</span><span>{status}</span></div></div>"
            )
        cards.append(
            f'<div class="mode-card {mode}"><div class="mode-title"><h3>{h(MODE_LABEL[mode])}</h3><small>{len(group)} 轮</small></div>'
            f"<p>{h(descriptions[mode])}</p>{''.join(items)}"
            f'<div class="mode-foot">条长以 {len(rows)} 轮中最大耗时 {max_duration:.1f} 秒为统一刻度。轮次不是严格同条件重复，不能据此给出固定倍率。</div></div>'
        )
    return "".join(cards)


def render_overview_rows(rows: list[dict[str, Any]]) -> str:
    out = []
    for r in rows:
        runtime = r["runtime_status"]
        runtime_cls = "green" if runtime == "completed" else "red"
        out.append(
            f'<tr><td data-label="轮次"><a href="#run-{h(r["id"])}"><strong>{h(r["id"])}</strong></a><span class="sub">{h(r["mode_label"])}</span></td>'
            f'<td data-label="条件"><span class="pill {r["group_tone"]}">{h(r["group"])}</span><span class="sub">{h(r["prompt"])} · {r["started"]:%H:%M:%S}</span></td>'
            f'<td data-label="总耗时"><strong class="num">{r["duration_s"]:.1f} s</strong><span class="sub">{r["ended"]:%H:%M:%S} 结束</span></td>'
            f'<td data-label="决策 / 复核"><strong class="num">{r["decisions"]} / {r["reviews"]}</strong><span class="sub">复核累计 {r["review_elapsed_s"]:.1f} s</span></td>'
            f'<td data-label="动作记录 / 有效控件"><strong class="num">{r["action_records"]} / {r["success_controls"]}</strong><span class="sub">{h(r["semantic"])}</span></td>'
            f'<td data-label="首段中位"><strong class="num">{r["ttft_median_s"]:.2f} s</strong><span class="sub">provider_ttft_ms</span></td>'
            f'<td data-label="终点状态"><span class="pill green">画面：黑碗入盘</span><span class="pill {runtime_cls}">{runtime}</span><span class="sub">模型 done · 夹爪 {r["final_grip"]:.0f} mm</span></td></tr>'
        )
    return "".join(out)


def render_breakdown(rows: list[dict[str, Any]]) -> str:
    out = []
    for r in rows:
        total = r["duration_s"]
        parts = [
            ("seg-model", r["model_elapsed_s"], "模型决策"),
            ("seg-review", r["review_elapsed_s"], "复核"),
            ("seg-ui", r["ui_elapsed_s"], "成功控件执行"),
            ("seg-other", r["other_s"], "其余"),
        ]
        bar = "".join(
            f'<i class="{cls}" style="width:{100 * v / total:.3f}%" title="{label} {v:.2f} 秒"></i>'
            for cls, v, label in parts
        )
        detail = " · ".join(f"{label} {v:.1f}s" for _, v, label in parts)
        share = 100 * (r["model_elapsed_s"] + r["review_elapsed_s"]) / total
        out.append(
            f'<div class="bd-row"><div class="bd-name">{h(r["id"])}<small>{h(r["mode_short"])} · {h(r["group"])}</small></div>'
            f'<div class="stack" aria-label="{h(detail)}">{bar}</div><div class="bd-total">{r["duration_s"]:.1f} s</div>'
            f'<div class="bd-detail"><span>{h(detail)}</span><span>模型+复核占 {share:.1f}%</span></div></div>'
        )
    return "".join(out)


def render_insights(rows: list[dict[str, Any]]) -> str:
    by_id = {r["id"]: r for r in rows}
    numeric = [r for r in rows if r["mode"] == "numeric"]
    drag = [r for r in rows if r["mode"] == "axis"]
    click = [r for r in rows if r["mode"] == "button"]
    t1, t2 = by_id["xyz-1"], by_id["xyz-2"]
    g1, g2 = by_id["xyz-group"], by_id["xyz-group-2"]
    c1, c2 = by_id["click-1"], by_id["click-2"]
    sem_drag = sum(r["drag_moves"] for r in drag)
    drag_ui = " 与 ".join(f"{r['ui_elapsed_s']:.1f}" for r in drag)
    drag_decisions = number_range([r["decisions"] for r in drag], 0)
    items = [
        (
            "01",
            "与点按相比，增量样本减少了模型往返",
            f"增量 {len(numeric)} 轮为 {number_range([r['decisions'] for r in numeric], 0)} 次决策，点按 {len(click)} 轮为 {number_range([r['decisions'] for r in click], 0)} 次；两轮拖拽各为 {drag_decisions} 次。失焦的向量输入需要 click + type + Enter，已聚焦时通常只需 type + Enter；相比逐拍点按，它把 X/Y/Z 合成一次提交并减少等待新图的往返。但决策数不单独决定快慢：xyz-2 有 {t2['decisions']} 次决策，仍比各 {drag_decisions} 次的拖拽轮更慢。",
        ),
        (
            "02",
            f"同样 {t1['vector_moves']} 个向量，两轮耗时相差一倍多",
            f"xyz-1 有 {t1['decisions']} 次决策、耗时 {t1['duration_s']:.1f} 秒；xyz-2 有 {t2['decisions']} 次决策、耗时 {t2['duration_s']:.1f} 秒，还触发 {t2['reviews']} 次复核，共 {t2['review_elapsed_s']:.1f} 秒。两轮都完成了 {t1['vector_moves']} 个向量，差异来自模型如何拆指令、是否复核以及每次响应快慢。",
        ),
        (
            "03",
            f"两次使用分组提示，均为 {g1['action_records']} 条记录、{g1['decisions']} 次决策",
            f"xyz-group 与 xyz-group-2 都产出 {g1['action_records']} 条动作记录、均为 {g1['decisions']} 次决策（平均每轮约 {g1['action_records'] / g1['decisions']:.2f} 条）；xyz-2 则是 {t2['action_records']} 条记录、{t2['decisions']} 次决策。两轮分组试验的决策数相同，耗时仍差 {g1['duration_s'] - g2['duration_s']:.1f} 秒；首段中位 {g1['ttft_median_s']:.2f} 对 {g2['ttft_median_s']:.2f} 秒，复核 {g1['review_elapsed_s']:.2f} 对 {g2['review_elapsed_s']:.2f} 秒。",
        ),
        (
            "04",
            "拖拽执行耗时更长，点按的决策次数更多",
            f"两轮拖拽合计 {sem_drag} 次成功拖拽，成功控件执行分别为 {drag_ui} 秒，单次最长约 {max(r['max_ui_action_s'] for r in drag):.1f} 秒；增量轮为 {min(r['ui_elapsed_s'] for r in numeric):.1f}–{max(r['ui_elapsed_s'] for r in numeric):.1f} 秒。点按控件执行只有 {number_range([r['ui_elapsed_s'] for r in click], 1, ' s')}，但两轮用到 {number_range([r['decisions'] for r in click], 0)} 次决策与 {number_range([r['reviews'] for r in click], 0)} 次复核，总耗时为 {number_range([r['duration_s'] for r in click], 1, ' s')}。",
        ),
        (
            "05",
            "复核和指令错误会增加等待",
            f"click-1 的 {c1['reviews']} 次复核累计 {c1['review_elapsed_s']:.1f} 秒，占总时长 {100 * c1['review_elapsed_s'] / c1['duration_s']:.0f}%（模型决策 {c1['model_elapsed_s']:.1f} 秒仍是最大项）；click-2 有 {c2['failed_controls']} 次非左键点击被策略拦截，复核为 {c2['reviews']} 次、累计 {c2['review_elapsed_s']:.1f} 秒，仍需 {c2['duration_s']:.1f} 秒。指令是否干净、是否触发复核，会明显改变最终耗时。",
        ),
        (
            "06",
            "动作回执到帧归档很短，模型等待更大",
            f"从每步最后一条非 done 动作回执到后帧归档的中位数为 {min(r['capture_median_ms'] for r in rows):.1f}–{max(r['capture_median_ms'] for r in rows):.1f} ms（每步一次，包含动作稳定等待与截图归档），而 {len(rows)} 轮模型首段中位为 {number_range([r['ttft_median_s'] for r in rows], 2, ' s')}。这个口径不等同纯截图编码；它说明已记录的取帧段很短，继续提速应先减少无效决策、复核和异常输出，并另做流式决策与截图并行的对照试验。",
        ),
    ]
    return "".join(
        f'<div class="insight"><div class="idx">{idx}</div><h3>{h(title)}</h3><p>{h(body)}</p></div>'
        for idx, title, body in items
    )


def render_target_appendix(row: dict[str, Any]) -> str:
    prompt = row["model_input"]
    card = render_run_card(row)
    return f"""<div class="split-grid">
      <div class="subcard"><h4>基座坐标面板的双向同步逻辑</h4><div class="next-list">
        <div class="next-item"><b>1</b><div><strong>状态 → 界面：</strong>拖动 gizmo、点按微调或回车移动后，仿真状态更新；面板的三个坐标读数随之刷新。目标模式下，未编辑的输入框也会按当前 TCP 回填。</div></div>
        <div class="next-item"><b>2</b><div><strong>界面 → 状态：</strong><code>增量</code>把输入视为 <code>当前值 + Δ</code>；<code>目标</code>把输入视为基座系绝对坐标，再换算为相对当前值的 Δ。两条路径最终都走同一个 <code>moveEE(..., 'world')</code> 与限位/平面检查。</div></div>
        <div class="next-item"><b>3</b><div><strong>反馈闭环：</strong>执行后用实际 TCP 位置回算到位偏差、清空或回填输入；拖拽、数值和三轴微调共用同一状态反馈，所以界面读数不是固定文本。</div></div>
        <div class="next-item"><b>4</b><div><strong>本轮验证边界：</strong>这一轮只确认“切到目标模式 + 输入绝对坐标 → 移动 → 读数同步 → 放稳”的主链路；旋转、碰撞/超限、全部 IK 边界未穷举。</div></div>
      </div></div>
      <div class="subcard"><h4>这一轮观察到了什么</h4><p style="margin:0 0 8px;color:#45535f;font-size:13px">{h(row["note"])}</p><p style="margin:0 0 8px;color:var(--muted);font-size:12px">模拟器入口：本机回环 <code>index.html?control=axis#focus</code>（项目内源目录 <code>skydive-in-robotics/web</code>）；短提示仍为“将桌面中央的黑碗放到白盘上”，另附目标模式说明。</p><p style="margin:0;color:var(--muted);font-size:12px">全部记录共 9 次：主 8 轮 + 本次目标补测。它晚于主 8 轮完成，因此上面所有“8 轮”统计、柱状图和结论都不包含这次补测；单轮耗时只记录事实，不用于证明目标模式比增量模式快或慢。</p></div>
    </div>
    <details style="margin-top:14px"><summary><span>目标模式的实际任务文字</span><span class="pill">prompt</span></summary><div><pre class="prompt">{h(prompt)}</pre></div></details>
    {card}"""


def render_run_jumps(rows: list[dict[str, Any]]) -> str:
    return "".join(
        f'<a href="#run-{h(r["id"])}"><span class="pill {r["tone"]}" style="padding:1px 6px">{h(r["mode_short"])}</span>{h(r["id"])} · {r["duration_s"]:.1f}s</a>'
        for r in rows
    )


def build_report(
    runs_dir: Path, template_path: Path, output_path: Path
) -> dict[str, Any]:
    rows = [load_run(runs_dir, name, RUN_CONFIG[name]) for name in MAIN_RUNS]
    assets: dict[str, str] = {}
    target_row = load_run(runs_dir, "xyz-target", RUN_CONFIG["xyz-target"])
    all_rows = rows + [target_row]
    for row in all_rows:
        expected_status = "paused" if row["id"] == "drag-2" else "completed"
        require(row["runtime_status"] == expected_status, row["id"])
        require(row["model_done"] and row["final_grip"] == 80.0, row["id"])
        require(row["capture_median_ms"] is not None, row["id"])
        collect_assets(runs_dir, row, assets)

    by_id = {r["id"]: r for r in rows}
    require(
        (
            by_id["xyz-1"]["vector_moves"],
            by_id["xyz-1"]["grips"],
            by_id["xyz-1"]["action_records"],
        )
        == (7, 2, 24),
        "recorded control counts",
    )
    require(by_id["click-1"]["reviews"] == 5, "recorded control counts")
    require(by_id["click-2"]["failed_controls"] == 4, "recorded control counts")
    require(by_id["xyz-2"]["vector_moves"] == 7, "recorded control counts")
    require(
        (
            by_id["xyz-group"]["action_records"],
            by_id["xyz-group"]["decisions"],
        )
        == (
            by_id["xyz-group-2"]["action_records"],
            by_id["xyz-group-2"]["decisions"],
        )
        == (27, 11),
        "recorded control counts",
    )

    completed = sum(r["runtime_status"] == "completed" for r in all_rows)
    page = template_path.read_text(encoding="utf-8")
    date_label = max(r["ended"] for r in all_rows).strftime("%Y.%m.%d")
    sections = {
        "RUN_TOTAL": str(len(all_rows)),
        "COMPLETED_TOTAL": str(completed),
        "TEST_SCOPE": "8 轮主对照 + 1 轮绝对目标补测",
        "HERO_STATS": render_hero_stats(rows),
        "VERDICTS": render_verdicts(rows),
        "GROUP_LANES": render_group_lanes(rows),
        "PROMPT_BLOCKS": render_prompt_blocks(rows),
        "MODE_CARDS": render_mode_cards(rows),
        "OVERVIEW_ROWS": render_overview_rows(rows),
        "BREAKDOWN": render_breakdown(rows),
        "INSIGHTS": render_insights(rows),
        "RUN_JUMPS": render_run_jumps(rows),
        "RUN_CARDS": "".join(
            render_run_card(r, number=i) for i, r in enumerate(rows, 1)
        ),
        "APPENDIX": render_target_appendix(target_row),
        "DATE": h(date_label),
        "ASSETS_JSON": script_json(assets),
    }
    for key, value in sections.items():
        marker = "@@" + key + "@@"
        require(marker in page, f"Template marker missing: {marker}")
        page = page.replace(marker, value)
    require("@@" not in page, "Unresolved template marker")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(page, encoding="utf-8")
    return {
        "output": str(output_path),
        "main_runs": len(rows),
        "appendix_runs": 1,
        "images": len(assets),
        "bytes": output_path.stat().st_size,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs",
        type=Path,
        default=DEFAULT_RUNS,
        help="Directory containing tcp-runs/*/case.json",
    )
    parser.add_argument(
        "--template", type=Path, default=DEFAULT_TEMPLATE, help="HTML template path"
    )
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_OUTPUT, help="Output HTML path"
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = build_report(
        args.runs.resolve(), args.template.resolve(), args.output.resolve()
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
