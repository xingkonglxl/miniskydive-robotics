"""Build an offline comparison from the manually reviewed MiniSkydive simulator runs."""

import argparse
import base64
import json
from datetime import datetime, timezone, timedelta
from html import escape
from pathlib import Path
from report_utils import (
    capture_lag_ms_by_step,
    median_or_none as mid,
    model_family,
    read_json,
    require,
)

ROOT = Path(__file__).resolve().parent / "loop-speed"
VERSION = {"before": "原版", "trial": "首轮尝试", "after": "最终优化版"}
MODE = {"button": "点按", "axis": "拖拽"}


def fmt(v, digits=2):
    return "—" if v is None else f"{v:,.{digits}f}"


def tokens(call):
    return (call.get("usage") or {}).get("input_tokens")


def extract(root, item):
    p = root / item["run"]
    d = read_json(p / "case.json")
    require(model_family(d) == "GPT" and d["effort"] == "low", item["run"])
    require(d["page_setup"]["viewport"] == {"width": 1280, "height": 828}, item["run"])
    require(d["page_setup"]["scene"]["sceneId"] == "spatial03", item["run"])
    require(type(item["ok"]) is bool and item["version"] in VERSION, "review metadata")
    fast, ref = d["fast_calls"], d["reflection_calls"]
    require(len(d["steps"]) == len(fast), item["run"])
    provider_by_step = {
        s["step"]: c.get("provider_ttft_ms") for s, c in zip(d["steps"], fast)
    }
    times = capture_lag_ms_by_step(d["events"], allowed_verbs={"drag", "click", "move"})
    acts = [
        json.loads(s)
        for s in (p / "action_log.jsonl").read_text().splitlines()
        if s.strip()
    ]
    actions = {a["index"]: a for a in acts}
    shots = [("initial.jpg", "初始状态")]
    for i in item["frames"]:
        a = actions[int(i)]
        tag = {"click": "点击", "drag": "拖拽", "move": "移动"}.get(a["verb"], "动作")
        grip = (a.get("after_state") or {}).get("gripperMm")
        label = f"动作 {i:02d} · {tag}"
        if grip is not None:
            label += f" · 夹爪 {grip:.1f} mm"
        shots.append((f"action_frames/action_{i:02d}.jpg", label))
    shots.append(("final.jpg", "终图 · " + ("通过" if item["ok"] else "未通过")))
    return dict(
        item,
        mode=d["control"],
        directory=p,
        shots=shots,
        steps=d["steps"],
        ack=times,
        provider_ttft_by_step=provider_by_step,
        runtime=d["runtime_result"]["status"],
        started=datetime.fromisoformat(d["started_at"]).astimezone(
            timezone(timedelta(hours=8))
        ),
        wall=d["duration_s"],
        decisions=len(fast),
        reviews=len(ref),
        decision_s=sum(c["elapsed_ms"] for c in fast) / 1000,
        review_s=sum(c["elapsed_ms"] for c in ref) / 1000,
        first=mid(
            c["provider_ttft_ms"] / 1000
            for c in fast
            if c.get("provider_ttft_ms") is not None
        ),
        frame=mid(times.values()),
        inputs=mid(tokens(c) for c in fast),
        prompt=d["model_input"],
    )


def compare(rows, mode):
    title = MODE[mode]
    group = [r for r in rows if r["mode"] == mode]
    parts = []
    success_times = {}
    scale = max([r["wall"] for r in group] + [1])
    for version, name in VERSION.items():
        runs = [r for r in group if r["version"] == version]
        ok = [r for r in runs if r["ok"]]
        wall = mid(r["wall"] for r in runs)
        passed = mid(r["wall"] for r in ok)
        success_times[version] = passed
        parts.append(
            f'<div class="compare {version}"><label>{name} <small>通过 {len(ok)}/{len(runs)}</small></label>'
            f'<div class="track"><div style="width:{100 * wall / scale:.3f}%"></div></div><b>{wall:.1f} s</b></div>'
        )
    note = "原版和最终优化版都有通过记录时，才比较完成速度。"
    a, b = success_times.get("before"), success_times.get("after")
    if a is not None and b is not None:
        note = f"原版 → 最终优化版：{a:.1f} → {b:.1f} 秒，" + (
            f"耗时{'减少' if b < a else '增加'} {abs(1 - b / a):.1%}。"
            if abs(a - b) > 0.05
            else "耗时接近。"
        )
        if success_times["trial"] is not None:
            note += " 首轮尝试保留在报告里，便于核对优化取舍。"
    return f"<section><h3>{title}控制</h3>{''.join(parts)}<p>{note}</p></section>"


def cells(pairs):
    return "".join(f'<td data-label="{k}">{v}</td>' for k, v in pairs)


def table(labels, lines):
    return (
        "<table><thead><tr>"
        + "".join(f'<th scope="col">{s}</th>' for s in labels)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + cells(zip(labels, line)) + "</tr>" for line in lines)
        + "</tbody></table>"
    )


def badge(r):
    return (
        '<span class="pass">已放稳</span>'
        if r["ok"]
        else '<span class="fail">未通过</span>'
    )


def overview(rows):
    return table(
        [
            "轮次",
            "验收",
            "总耗时 / s",
            "决策 / 次",
            "首字 / s",
            "复核 / 次",
            "复核 / s",
            "取帧 / ms",
            "输入 / tokens",
        ],
        [
            [
                f'<a href="#c{i}">{i:02d} · {MODE[r["mode"]]} · {VERSION[r["version"]]}</a>',
                badge(r),
                fmt(r["wall"], 1),
                r["decisions"],
                fmt(r["first"]),
                r["reviews"],
                fmt(r["review_s"], 1),
                fmt(r["frame"], 0),
                fmt(r["inputs"], 0),
            ]
            for i, r in enumerate(rows, 1)
        ],
    )


def step_table(r):
    data = []
    for s in r["steps"]:
        actions = s["actions"]
        lines = []
        for a in actions:
            # Render only the simulator command, never debug output or model commentary.
            verb, args = a["verb"], a["args"]
            keys = {
                "click": ["x", "y"],
                "move": ["x", "y"],
                "wait": ["ms"],
                "drag": ["x1", "y1", "x2", "y2"],
            }.get(verb, [])
            cmd = escape(" ".join([verb] + [str(args[k]) for k in keys]))
            if not (a.get("result") or {}).get("ok"):
                cmd += " · 未确认"
            lines.append(cmd)
        elapsed = sum((a.get("result") or {}).get("elapsed_ms", 0) for a in actions)
        data.append(
            [
                f"{s['step']:02d}",
                "<br>".join(lines) or "无指令",
                fmt(r["provider_ttft_by_step"].get(s["step"]), 0),
                fmt(s.get("llm_elapsed_ms"), 0),
                fmt(elapsed if actions else None, 0),
                fmt(r["ack"].get(s["step"]), 0),
                fmt((s.get("reflection") or {}).get("elapsed_ms"), 0),
                fmt(tokens(s), 0),
            ]
        )
    return table(
        [
            "决策步",
            "实际指令",
            "请求首字",
            "决策",
            "执行",
            "取帧",
            "复核",
            "输入 tokens",
        ],
        data,
    )


def evidence(r, i):
    pics = []
    for path, title in r["shots"]:
        jpg = base64.b64encode((r["directory"] / path).read_bytes()).decode("ascii")
        pics.append(
            f'<button class="shot" type="button"><img width="1280" height="828" src="data:image/jpeg;base64,{jpg}" '
            f'alt="{escape(title, quote=True)}"><span>{escape(title)}</span></button>'
        )
    return f"""<article id="c{i}">
    <header><h3>{i:02d} / {MODE[r["mode"]]} · {VERSION[r["version"]]} {badge(r)}</h3><b>{fmt(r["wall"])} 秒</b></header>
    <p>{escape(r["note"])}</p>
    <div class="shots">{"".join(pics)}</div>
    <p class="hint">{r["started"]:%Y-%m-%d %H:%M:%S}（北京时间） · 系统报告 {escape(r["runtime"])} · 决策请求累计 {r["decision_s"]:.1f} s · 复核累计 {r["review_s"]:.1f} s</p>
    <details><summary>逐步核对指令与耗时 · {r["decisions"]} 次决策</summary>
    <p>时间单位为毫秒。请求首字取 <code>provider_ttft_ms</code>（从打开模型流式请求到收到第一段内容），已包含在决策内，流式执行可能与输出重叠；同一步多次执行合计。复核列取运行时回执，概览统计所有复核请求（包括重试）。</p>
    {step_table(r)}</details></article>"""


def build(runs, output):
    rows = [extract(runs, item) for item in read_json(ROOT / "review.json")]
    require(rows and len({r["run"] for r in rows}) == len(rows), "comparison groups")
    require(len({r["prompt"] for r in rows}) == 1, "comparison groups")
    require({r["mode"] for r in rows} == set(MODE), "comparison groups")
    require(
        all(
            {r["version"] for r in rows if r["mode"] == mode} == set(VERSION)
            for mode in MODE
        ),
        "comparison groups",
    )
    changes = read_json(ROOT / "changes.json")
    sections = {
        "DATE": max(r["started"] for r in rows).strftime("%Y.%m.%d"),
        "RUNS": str(len(rows)),
        "SUMMARY": "".join(compare(rows, m) for m in MODE),
        "CHANGES": (
            "<h2>哪些环节做了调整</h2><section>"
            + "".join(f"<h3>{escape(t)}</h3><p>{escape(b)}</p>" for t, b in changes)
            + "</section>"
        ),
        "OVERVIEW": overview(rows),
        "PROMPT": escape(rows[0]["prompt"]),
        "EVIDENCE": "".join(evidence(r, i) for i, r in enumerate(rows, 1)),
    }
    page = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    for key, val in sections.items():
        placeholder = "@@" + key + "@@"
        require(placeholder in page, "template markers")
        page = page.replace(placeholder, val)
    require("@@" not in page, "template markers")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page, encoding="utf-8")
    print(
        f"{len(rows)} runs, {sum(len(r['shots']) for r in rows)} screenshots → {output}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=ROOT / "runs")
    parser.add_argument("--output", type=Path, default=ROOT / "report.html")
    args = parser.parse_args()
    build(args.runs, args.output)
