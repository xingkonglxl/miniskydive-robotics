"""Build offline single- and dual-arm comparisons from local runs and human reviews."""

from __future__ import annotations

import argparse
import base64
import io
import json
from datetime import datetime
from html import escape
from pathlib import Path

from PIL import Image

from report_utils import median_or_none, read_json

MODES = {
    "base": "原增量面板",
    "mini": "专注面板",
    "slim": "专注面板 · 短提示",
    "repeat": "短提示 · 复测",
    "dual": "双臂首次测试",
    "dual2": "双臂调优复测",
}
DUAL_TITLES = {
    "lift_pot": "双臂抬锅",
    "stack_blocks_two": "积木堆叠",
    "sort_blocks_two": "双色分拣",
}
SCENES = (
    "spatial03",
    "spatial06",
    "block",
    "can",
    "ring",
    "stack",
    "serve",
    *DUAL_TITLES,
)
VERDICTS = {None: "待复核", True: "通过", False: "未通过"}


def lines(path):
    if path.exists():
        with path.open(encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    yield json.loads(line)


def pose(state):
    arms = [state] if "tcp" in state else [state["left"], state["right"]]
    return [(arm["tcp"], arm["gripperMm"]) for arm in arms]


def first_motion(run, actions):
    """Measure receipt time, not when a pointer moved or a field received focus."""
    submitted = next(
        (e["ts"] for e in lines(run / "diagnostics.log") if e["kind"] == "task_submit"),
        None,
    )
    initial = run / "initial_get_state.json"
    if not submitted or not initial.exists():
        return None
    before = pose(read_json(initial))
    for action in actions:
        after = pose(action["after_state"])
        if action["ok"] and before != after:
            receipt = datetime.fromisoformat(action["finished_at"])
            return (receipt - datetime.fromisoformat(submitted)).total_seconds()
        before = after
    return None


def load(path, reviews):
    run = path.parent
    data = read_json(path)
    state = data.get("final_state") or {}
    scene = data.get("scene") or state["sceneId"]
    if state and scene != state["sceneId"]:
        raise ValueError(f"Scene mismatch: {run.name}")
    review = reviews.get(run.name, {})
    passed = review.get("passed")
    if passed is not None and type(passed) is not bool:
        raise ValueError(f"Invalid review: {run.name}")
    mode = run.name.removesuffix("-" + scene)
    metrics = data.get("metrics") or {}
    actions = list(lines(run / "action_log.jsonl"))
    first = metrics.get("ttft_first_ms")
    return dict(
        run=run,
        scene=scene,
        title=state.get("sceneTitle") or DUAL_TITLES.get(scene, scene),
        instruction=state.get("instruction", ""),
        mode=mode,
        config=f"{data['model']} · {data['effort']}",
        duration=data.get("duration_s"),
        ttft=first / 1000 if first is not None else None,
        motion=first_motion(run, actions),
        calls=metrics.get("fast_calls", "—"),
        reflections=metrics.get("reflection_calls", "—"),
        actions=len(actions),
        errors=sum(not a["ok"] for a in actions),
        status=data.get("status") or "未启动",
        done=data.get("model_reported_done"),
        passed=passed,
        note=review.get("note", ""),
    )


def frame(path, caption):
    if not path.is_file():
        return "<span>缺少画面</span>"
    buffer = io.BytesIO()
    with Image.open(path, formats=["JPEG"]) as im:
        im.thumbnail((1040, 750), Image.Resampling.LANCZOS)
        im.convert("RGB").save(buffer, format="JPEG", quality=84, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    return f"""<button type="button" class="shot"><img loading="lazy" alt="{escape(caption)}"
      src="data:image/jpeg;base64,{encoded}"></button>"""


def seconds(value):
    return "—" if value is None else f"{value:.2f} s"


def overview(rows):
    passed = [r for r in rows if r["passed"]]
    reviewed = sum(r["passed"] is not None for r in rows)
    count = len(passed)
    rate = f"{count / reviewed:.0%}" if reviewed else "待复核"
    duration = seconds(median_or_none(r["duration"] for r in passed))
    return f"""<article><h3>{escape(rows[0]["label"])}</h3>
      <div class="pair"><span>通过率<b>{rate}</b></span>
      <span>通过用时中位数<b>{duration}</b></span></div>
      <small>通过 {count} / 已验 {reviewed}　·　待复核 {len(rows) - reviewed}</small></article>"""


def comparison(row, limit):
    duration = row["duration"]
    width = 100 * (duration or 0) / limit
    verdict = VERDICTS[row["passed"]]
    label = escape(row["label"])
    return f"""<tr><th scope="row">{label}
      <span class="tag" data-verdict="{verdict}">{verdict}</span></th>
      <td data-name="总用时"><div class="time"><b>{seconds(duration)}</b>
      <div class="scale"><i style="width:{width:.2f}%"></i></div></div></td>
      <td data-name="首段等待">{seconds(row["ttft"])}</td>
      <td data-name="首动回执">{seconds(row["motion"])}</td>
      <td data-name="决策 / 复核">{row["calls"]} / {row["reflections"]}</td>
      <td data-name="动作 / 报错">{row["actions"]} / {row["errors"]}</td></tr>"""


def evidence(row):
    done = {True: "已报完成", False: "未报完成", None: "无记录"}[row["done"]]
    caption = f"{row['title']} · {row['label']}"
    images = "".join(
        f"<figure>{frame(row['run'] / path, caption + ' · ' + label)}<figcaption>{label}</figcaption></figure>"
        for path, label in [("initial.jpg", "开始"), ("final.jpg", "结束")]
    )
    return f"""<section class="proof"><h3>{escape(row["label"])} · {VERDICTS[row["passed"]]}</h3>
      <small>运行状态：{escape(row["status"])}　/　模型：{done}</small>
      <p>{escape(row["note"] or "没有人工备注。")}</p><div class="views">{images}</div></section>"""


def scene_card(rows, number, limit):
    first = rows[0]
    return f"""<section class="card"><header><span>{number:02d}</span><h2>{escape(first["title"])}</h2>
      <p>{escape(first["instruction"])}</p></header>
      <table aria-label="{escape(first["title"])}对照"><thead><tr>
      <th scope="col">方案与人工验收</th><th scope="col">总用时</th><th scope="col">首段等待</th>
      <th scope="col">首动回执</th><th scope="col">决策 / 复核</th><th scope="col">动作 / 报错</th>
      </tr></thead><tbody>{"".join(comparison(row, limit) for row in rows)}</tbody></table>
      <details><summary>查看前后画面与验收备注</summary>
      {"".join(evidence(row) for row in rows)}</details></section>"""


def suite(rows, anchor, name):
    configs = {r["config"] for r in rows}
    rank = {name: i for i, name in enumerate(MODES)}
    rows.sort(key=lambda r: rank.get(r["mode"], len(rank)))
    modes, scenes = {}, {}
    for row in rows:
        label = MODES.get(row["mode"], row["mode"])
        row["label"] = label if len(configs) == 1 else f"{label} · {row['config']}"
        modes.setdefault(row["label"], []).append(row)
        scenes.setdefault(row["scene"], []).append(row)
    order = [s for s in SCENES if s in scenes] + sorted(scenes.keys() - set(SCENES))
    limit = max(r["duration"] or 0 for r in rows) or 1
    cards = "".join(scene_card(scenes[s], i, limit) for i, s in enumerate(order, 1))
    return f"""<section id="{anchor}"><div class="group">
    <h2>{name}　·　{len(scenes)} 个任务　/　{len(rows)} 次运行</h2>
    <p>{escape("，".join(sorted(configs)))}</p></div>
    <div class="overview">{"".join(overview(group) for group in modes.values())}</div>
    {cards}</section>"""


def render(runs, reviews, dual_runs=None):
    groups, links = [], []
    included = set()
    for root, anchor, name in [
        (runs, "single", "单臂抓放"),
        (dual_runs, "dual", "双臂协作"),
    ]:
        if not root:
            continue
        rows = [
            load(path, reviews) for path in sorted(root.glob("*/loop_summary.json"))
        ]
        if not rows:
            continue
        included.update(row["run"].name for row in rows)
        groups.append(suite(rows, anchor, name))
        links.append(f'<a href="#{anchor}">{name} ↓</a>')
    if not groups:
        raise ValueError("No loop summaries found")
    # Optional editorial notes apply only to the exact set of reviewed runs.
    analysis = ""
    if included == reviews.keys() - {"_analysis"}:
        analysis = "".join(
            f'<article class="finding"><h2>{escape(title)}</h2><p>{escape(body)}</p></article>'
            for title, body in reviews.get("_analysis", {}).items()
        )
    return f"""{HEAD}<main>
    <div class="intro"><small>MINISKYDIVE　/　ROBOTICS LAB</small><h1>机械臂仿真 · 实测对照</h1>
    <nav>{"".join(links)}</nav></div>
    <p class="note">按单臂和双臂分组，只有已验收的运行计入通过率，模型自报完成不代表验收通过。
    部分测试并行访问同一模型服务，排队和场景难度会影响用时。样本很小，建议按同一任务比较。</p>
    {analysis}{"".join(groups)}{FOOT}"""


HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>MiniSkydive · 机械臂实测对照</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f2f5f6;color:#1a3240;font:15px/1.6 system-ui,"PingFang SC",sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{width:min(1152px,100%);margin:auto;padding:30px 24px 56px}
h1,h2,h3,p,figure{margin:0}h1{font-size:clamp(26px,4vw,40px);margin:8px 0}h2{font-size:21px}h3{font-size:16px}
small,figcaption,.note,header p,footer{font-size:14px;color:#526570}
.intro{background:linear-gradient(115deg,#103345,#105553);color:white;padding:30px;border-radius:20px}
.intro small{font-weight:700;color:#91e8d1;letter-spacing:1px}
.group,nav{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap}
.group{justify-content:space-between;padding:12px 4px 0}
.group p{color:#526570}
nav a{color:#ddf3ef;background:#ffffff18;text-decoration:none;border-radius:8px;padding:6px 14px}
nav a:hover,nav a:focus-visible{background:#ffffff36}
.overview,.views{display:grid;gap:14px;margin:16px 0}
.overview{grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr))}
article,.card{min-width:0;background:white;border:1px solid #dce5e9;border-radius:16px;padding:20px}
.pair,header{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px}
.pair{margin:14px 0;justify-content:space-between;font-size:13px;color:#536578}
.pair b{display:block;font-size:21px;color:#006d61}
.note{margin:18px 6px 24px}
.finding{margin-bottom:12px;border-left:4px solid #128c80}
.finding h2{font-size:18px;line-height:1.4;margin-bottom:6px}
.finding p{white-space:pre-line}
.card{margin:16px 0;padding:24px}
header{margin-bottom:16px}
header span{font-weight:700;color:#007069;background:#e2f4ef;border-radius:7px;padding:3px 8px}
table{border-spacing:0;width:100%;text-align:right}
th,td{padding:14px 10px;vertical-align:middle;border-bottom:1px solid #e1e9ed}
thead th{font-size:14px;font-weight:550;background:#f3f7f9;color:#4b656c;white-space:nowrap}
tr>th:first-child,tr>:nth-child(2){text-align:left}
tbody th{font-weight:600;max-width:250px}
tr>:nth-child(2){width:24%}
.tag{font-size:12px;color:#695009;border-radius:4px;background:#fff4cf;margin-left:4px;padding:3px 7px;white-space:nowrap}
.tag[data-verdict="通过"]{background:#e3f5ee;color:#006545}
.tag[data-verdict="未通过"]{background:#ffebe3;color:#963813}
.scale{width:100%;min-width:80px;height:6px;background:#e8eef0;border-radius:5px;margin-top:5px}
i{display:block;height:100%;border-radius:inherit;background:#128c80}
summary{cursor:pointer;padding-top:15px;color:#096b65;font-weight:600}
.proof{margin-top:20px;padding-top:16px;border-top:1px solid #e1e9ed}
.proof p{margin-top:6px}
.views{grid-template-columns:1fr 1fr}
button{font:inherit;border:0;border-radius:10px;cursor:pointer;background:#e3f2ef;color:#12504b}
.shot{padding:0;width:100%;cursor:zoom-in}
img{display:block;width:100%;border-radius:10px}
figcaption{text-align:center}
dialog{width:min(1150px,96vw);padding:14px;border-radius:14px;border:0}
dialog::backdrop{background:#0b2733d9}
dialog div{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}
dialog button{padding:6px 18px;flex:none}
dialog img{max-height:78vh;object-fit:contain}
footer{padding:14px 4px}
footer p{margin-top:7px}
@media(max-width:860px){
main{padding:16px}.card,.intro,article{padding:16px}
table,tbody{display:block}
thead{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden}
tbody{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr))}
tbody tr{min-width:0;background:#f5f8f9;border-radius:12px;padding:12px}
tbody :is(th,td){display:flex;gap:6px;justify-content:space-between;padding:4px 0;border:none}
tbody th{max-width:none;border-bottom:1px solid #dae4e8;padding-bottom:8px;margin-bottom:4px}
tr td:nth-child(2){width:100%;text-align:right}
td:before{content:attr(data-name);font-size:14px;color:#526570}
.time{width:55%}
}
@media(max-width:580px){main{padding:10px}.card{padding:12px}.views{grid-template-columns:1fr}header{gap:6px 12px}header p{width:100%}}
</style><body>"""

FOOT = """<footer><h3>如何读这组数据</h3>
<p><b>总用时：</b>从提交任务到运行结束，含思考、动作和复核，不含加载网页。单臂和双臂各自按组内最长用时绘制进度条，越短越快。通过用时中位数仅取人工通过且有计时的记录。</p>
<p><b>首段等待：</b>从发起动作模型调用到收到第一段输出，取首个有记录的请求。<b>首动回执：</b>从提交任务到首次成功且任一手臂末端位姿或夹爪开度发生变化的动作完成，含稳定与记录时间；不等同第一帧运动出现时刻。</p>
<p><b>决策 / 复核：</b>分别是动作模型和复核模型的调用次数。<b>动作 / 报错：</b>页面操作记录数与其中返回失败的数量。运行已结束不代表任务已通过，缺少测量值显示为「—」。点击截图可放大。</p></footer>
</main>
<dialog aria-labelledby="caption"><div><b id="caption"></b><button type="button">关闭</button></div><img alt=""></dialog>
<script>
const dialog=document.querySelector("dialog");
document.querySelectorAll(".shot").forEach(button=>button.onclick=()=>{
  const image=button.querySelector("img");
  document.querySelector("#caption").textContent=image.alt;
  dialog.querySelector("img").src=image.src;
  dialog.showModal();
});
dialog.querySelector("button").onclick=()=>dialog.close();
</script></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, help="Single-arm run directory")
    parser.add_argument("--dual-runs", type=Path, help="Dual-arm run directory")
    parser.add_argument(
        "--reviews",
        type=Path,
        help='Run-name JSON map of {passed, note}; optional "_analysis" maps headings to plain text for the full batch.',
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not (args.runs or args.dual_runs):
        parser.error("Provide --runs or --dual-runs")
    reviews = read_json(args.reviews) if args.reviews else {}
    page = render(args.runs, reviews, args.dual_runs)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(page, encoding="utf-8")
    print(f"Written: {args.output}")


if __name__ == "__main__":
    main()
