"""Build the standalone review from public simulator frames & numeric records."""

import argparse
import base64
import io
import json
from pathlib import Path
from statistics import median

from PIL import Image


from report_utils import model_family, read_json, require, script_json

ROOT = Path(__file__).resolve().parent


def picture(path, width=840):
    buf = io.BytesIO()
    with Image.open(path) as im:
        im.thumbnail((width, width))
        im.convert("RGB").save(buf, "JPEG", quality=78, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def datum(root, folder, passed, note):
    p = root / folder
    d = read_json(p / "case.json")
    require(d["page_setup"]["scene"]["sceneId"] == "spatial03", folder)
    fast = d["fast_calls"]
    ref = d["reflection_calls"]
    tt = [v["ttft_ms"] for v in fast if v["ttft_ms"]]
    acts = (
        [json.loads(s) for s in (p / "action_log.jsonl").read_text().splitlines()]
        if (p / "action_log.jsonl").exists()
        else []
    )
    shots = []

    def shot(path, label, state, w=790):
        shots.append(
            {
                "url": picture(p / path, w),
                "label": label,
                "grip": round(state["gripperMm"], 2),
                "tcp": [round(x, 1) for x in state["tcp"]["positionMm"]],
            }
        )

    shot("initial.jpg", "初始画面", d["page_setup"]["scene"], 980)
    for a in acts:
        if a["verb"] not in ["click", "drag", "move"]:
            continue
        t = a["target"] or {}
        v = a["args"]
        if a["verb"] == "drag":
            title = "拖拽 (%d, %d) → (%d, %d)" % (v["x1"], v["y1"], v["x2"], v["y2"])
        else:
            title = (t.get("text") or "点击") + " (%d, %d)" % (v["x"], v["y"])
        if not a["ok"]:
            title += " · 未执行"
        shot(
            f"action_frames/action_{a['index']:02d}.jpg",
            f"{a['index']:02d}  {title}",
            a["after_state"],
        )
    shot(
        "final.jpg",
        "终图 · " + ("已放稳" if passed else "未完成"),
        d["final_state"],
        1180,
    )
    return dict(
        name=model_family(d),
        level={"high": "高", "low": "快速"}[d["effort"]],
        control="点按" if d["control"] == "button" else "拖拽",
        src=folder,
        duration=round(d["duration_s"], 1),
        ttft=round(median(tt) / 1000, 2) if tt else None,
        nf=len(fast),
        nr=len(ref),
        fast=round(sum(x["elapsed_ms"] for x in fast) / 1000, 1),
        review=round(sum(x["elapsed_ms"] for x in ref) / 1000, 1),
        state=d["runtime_result"]["status"],
        missed=sum(not a["ok"] for a in acts),
        passed=passed,
        note=note,
        shots=shots,
    )


CASES = [
    (
        "matrix/gpt-low-axis",
        True,
        "先下降、夹取，再抬起平移。第 11 个执行器动作松爪，第 12 个抬手。腕部画面中黑碗正立，白盘边缘完整可见。",
    ),
    (
        "matrix/gpt-high-axis",
        True,
        "直接用拖动距离控制行程。第 10 个执行器动作张开，随后退回。虽然动作模型没有输出 done，最终画面和复核结果都显示已完成。",
    ),
    (
        "matrix/gpt-low-button",
        True,
        "交替使用 50 和 20 mm 步长。第 21 个动作因按键字段异常未执行，第 22 个动作成功张开，随后抬手。",
    ),
    (
        "matrix/gpt-high-button",
        False,
        "已把碗移到盘子上方，但夹爪仍夹着碗，开度 73.61 mm。共 6 次点击附带非标准按键参数，被严格测试器拒绝。不能归因于点偏。",
    ),
    (
        "retry/ds-low-axis",
        False,
        "中间出现一次空夹，之后确实抓到了碗。终图夹爪开度 56.14 mm，碗悬在空中，白盘仍为空。",
    ),
    (
        "retry/ds-high-axis",
        False,
        "拖动多次未对准中央碗。闭合时开度到 0 mm，接着又打开，最后两只黑碗都在桌面。",
    ),
    (
        "retry/ds-low-button",
        False,
        "主要在改步长和水平位置，始终未闭合夹爪。运行时提前暂停，目标碗仍在原位。",
    ),
    (
        "retry/ds-high-button",
        False,
        "前几步在水平面反复调整，最后高度仍约 162 mm，未闭合夹爪。达到时限，未抓取。",
    ),
    (
        "retry/gpt-high-button",
        True,
        "与首轮一样使用严格规则，重新开始。第 24 个动作放开夹爪，随后抬手，目标正立于白盘内。",
    ),
    (
        "macmap/gpt-low-button",
        True,
        "按 Mac 的按键规则执行，所有鼠标动作仍须命中允许的控件。第 8 个动作抓取，第 20 个动作松爪，随后抬手确认。",
    ),
    (
        "macmap/gpt-high-button",
        False,
        "按 Mac 的按键规则执行，成功夹取和移到盘上方。180 秒时夹爪开度 73.61 mm，尚未释放。",
    ),
    ("matrix/ds-low-button", False, "修正前 · 首次动作请求即中断，未能控制夹爪。"),
    ("matrix/ds-low-axis", False, "修正前 · 首次动作请求即中断，没有拖动。"),
    ("matrix/ds-high-button", False, "修正前 · 操作 14 次后请求中断，目标碗还在原位。"),
    ("matrix/ds-high-axis", False, "修正前 · 首次动作请求中断，未发出控制命令。"),
]


def build(root, output):
    data = [datum(root, *c) for c in CASES]
    levels = read_json(root / "levels.json")
    require(
        len(levels) == 9 and all(v["hit"] and v["json"] for v in levels),
        "effort results",
    )
    for record in levels:
        if record["model"] not in ("GPT", "DeepSeek"):
            record["model"] = model_family(
                {"mode": "company_model", "model": record["model"]}
            )
    template = (ROOT / "report-template.html").read_text(encoding="utf-8")
    replacements = {
        "HERO": data[0]["shots"][-1]["url"],
        "EFFORT": picture(root / "effort-live.png", 880),
        "REF0": picture(root / "reference/a/00-start.png"),
        "REF1": picture(root / "reference/a/09-final.png"),
        "RUNS": script_json(data),
        "LEVELS": script_json(levels),
    }
    for key, val in replacements.items():
        marker = "__" + key + "__"
        require(marker in template, f"Template marker missing: {marker}")
        template = template.replace(marker, val)
    require(
        not any("__" + key + "__" in template for key in replacements),
        "template markers",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template, encoding="utf-8")
    review = [{k: v for k, v in row.items() if k != "shots"} for row in data]
    output.with_suffix(".json").write_text(
        json.dumps(review, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        output,
        output.stat().st_size,
        "bytes",
        len(data),
        "cases",
        sum(len(x["shots"]) for x in data),
        "frames",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs",
        type=Path,
        default=ROOT,
        help="Directory containing matrix/, retry/, macmap/, levels.json and reference images",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "report.html")
    args = parser.parse_args()
    build(args.runs, args.output)
