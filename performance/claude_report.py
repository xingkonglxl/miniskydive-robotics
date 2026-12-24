"""Build the offline 2026-12-22 report only for its original evidence."""

import argparse
import hashlib
import json
from base64 import b64encode
from pathlib import Path

base = Path(__file__).resolve().parent
DEFAULT_RESULTS = base / "claude-vision-results.json"
DEFAULT_RUNS = base / "tcp-runs"
DEFAULT_OUTPUT = base / "claude_report.html"
RESULTS_SHA256 = "e57da7843755b85331e27d752800e85c047af381826813d48f328f0b6d4a56e3"
FRAME_SHA256 = "ac5025f638f368c2a2eb019c6bfd2007733f78a5383dbdf6dd7537d4a67056bb"
models = {"opus": "Opus 5.6", "sonnet": "Sonnet 5.6"}
levels = {"low": "低", "medium": "中", "high": "高"}
inputs = {"default": "默认系统提示 · 截图", "text": "纯文字 · 11＋9"}


def load_results(path: Path) -> list[dict]:
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != RESULTS_SHA256:
        raise RuntimeError(
            "Results changed: review the new measurements before rebuilding."
        )
    return json.loads(payload)


def load_frame(runs_dir: Path) -> bytes:
    payload = (runs_dir / "xyz-group/initial.jpg").read_bytes()
    if hashlib.sha256(payload).hexdigest() != FRAME_SHA256:
        raise RuntimeError(
            "Input frame changed: review the new measurements before rebuilding."
        )
    return payload


def table(rows, kind):
    result = []
    for row in rows:
        model = models[row["model"]]
        level = row["effort"]
        if (kind == "main") != (row["input"] == "screenshot"):
            continue
        label = f"{levels[level]} · {level}" if kind == "main" else inputs[row["input"]]
        result.append(f"""<tr><th scope="row">{model}</th><td>{label}</td>
<td class="err">HTTP {row["http"]}</td><td>{row["fast"]} / {row["speed"]}</td>
<td>{row["elapsed_s"]:.2f} s</td></tr>""")
    return "".join(result)


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>Claude 5.6 ｜ MiniSkydive 仿真测试</title>
<style>
*{box-sizing:border-box}
:root{font-size:16px;--navy:#132c3c;--teal:#047269;--light:#e4edec;--dim:#4d6471;--rust:#a14421}
body{margin:0;background:#f1f5f5;color:var(--navy);font:1rem/1.75 system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{max-width:1088px;margin:auto;padding:28px 24px 48px}nav,footer{display:flex;flex-wrap:wrap;gap:6px 20px;justify-content:space-between;align-items:center;color:var(--dim);font-size:14px}
nav b{color:var(--teal);font-weight:750}h1,h2,h3,p,figure{margin:0}
h1{font-size:clamp(28px,4.5vw,50px);line-height:1.25;letter-spacing:-.025em;margin:10px 0 16px}
h2{font-size:clamp(21px,2.7vw,29px);line-height:1.45;margin:4px 0 10px}
h3{font-size:17px;margin-bottom:4px}
header,section{margin:18px 0;padding:clamp(17px,3.5vw,38px);border-radius:20px;background:white;border:1px solid #dce6e8}
header{color:white;background:linear-gradient(120deg,#112c3b,#123e4c 68%,#135253);border:0}
.eyebrow{font:bold 13px/1.6 system-ui;letter-spacing:.08em;color:var(--teal)}
header .eyebrow{color:#99ede0}header p{color:#e7f4f7;max-width:780px;font-size:17px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);border-top:1px solid #ffffff45;padding-top:16px;margin-top:24px;gap:16px}
.stats b{display:block;font:650 clamp(24px,3vw,34px)/1.3 system-ui;font-variant-numeric:tabular-nums}
.stats span{font-size:14px;color:#b7d5da}.stats .bright{color:#ffd3a9}
p+p{margin-top:10px}p.sub,figcaption,footer{font-size:14px;color:var(--dim)}
a{color:var(--teal);font-weight:650;text-underline-offset:4px}
a:focus-visible,summary:focus-visible{outline:3px solid #327bff;outline-offset:4px}
.panels{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:18px 0}
article{background:#f0f6f6;padding:18px 20px;border-radius:12px}
article p,li{font-size:15px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:100%;padding:16px;color:#ecf8f7;background:#122e3b;border-radius:12px;font-size:14px}
pre code{color:inherit;background:none;padding:0}
code{font:500 .92em/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;border-radius:5px;padding:2px 4px;color:#164b59;background:#e7f1f2}
ol{padding-left:1.4em;margin:12px 0}li{margin-bottom:9px}li::marker{color:var(--teal);font-weight:700}
table{border-spacing:0;width:100%;font-size:15px;text-align:left;font-variant-numeric:tabular-nums;margin:18px 0 12px}
thead th{background:#edf3f4;color:#395767;font-size:14px}thead th:first-child{border-radius:9px 0 0 9px}thead th:last-child{border-radius:0 9px 9px 0}
th,td{padding:11px 14px;vertical-align:middle}
tbody :is(th,td){border-bottom:1px solid var(--light)}tbody th{font-weight:600}tr :last-child{text-align:right}
.err{font-weight:650;color:var(--rust)}tbody tr:hover{background:#f7fbfc}
details{margin-top:18px;padding-top:14px;border-top:1px solid var(--light)}summary{font-weight:650;cursor:pointer;color:var(--teal)}
details[open] summary{margin-bottom:12px}
figure{margin:16px 0 0}figure img{vertical-align:top;width:100%;height:auto;background:#edf2f5;border-radius:12px}
figcaption{margin-top:8px}
.notice{background:#fff4ea;padding:16px 20px;border-radius:12px;border-left:4px solid #d48a4f;font-size:15px;margin:18px 0}
.notice b{color:#8d3f1e}
@media(max-width:760px){
main{padding:16px 12px 32px}header p{font-size:16px}.panels{grid-template-columns:1fr}.stats{gap:10px}.stats span{font-size:12px;display:block}
table,tbody{display:block}thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
tbody{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,255px),1fr));gap:10px}
tbody tr{display:grid;grid-template-columns:1fr auto;border:1px solid #dde9eb;padding:10px 13px;border-radius:12px;column-gap:6px}
tbody :is(th,td){border:0;padding:1px 0;font-size:14px}
tr th{color:var(--teal)}tr td:nth-child(2){text-align:right;font-weight:600}
tr td:nth-child(n+3){display:flex;justify-content:space-between;grid-column:1/-1}
tr td:nth-child(3){border-top:1px solid var(--light);padding-top:6px;margin-top:6px}
tr td:nth-child(3):before{content:"请求状态"}tr td:nth-child(4):before{content:"Fast / 速度"}tr td:nth-child(5):before{content:"直至报错"}
tr td:before{font-weight:400;color:var(--dim)}article{padding:15px}
}
@media print{body{background:white}main{padding:0}section,figure,article{break-inside:avoid}header,header p,header .eyebrow,.stats b,.stats span{color:black!important}}
</style></head>
<body><main>
<nav><b>MiniSkydive · 机械臂仿真</b><span>2026 年 12 月 22 日　/　视觉接入测试</span></nav>
<header><div class="eyebrow">CLAUDE 5.6　 /　 OPUS ＋ SONNET</div>
<h1>六组读图请求都被网关拒绝</h1>
<p>目标是让机械臂把桌面中央的黑碗放到白盘上。第一步先验证模型能否读出仿真画面里的坐标。两款模型都没有返回答案，因此还不能比较抓取成功率、速度或流畅度。</p>
<div class="stats"><div><b>2 × 3</b><span>模型 × 思考强度</span></div><div><b class="bright">0 / 6</b><span>收到读图答案</span></div><div><b>0</b><span>完整任务启动数</span></div></div>
</header>
<section><div class="eyebrow">01　/　实际回执</div>
<h2>请求开启 Fast，客户端仍显示关闭</h2>
<p>官方 Claude Code 2.1.354 以非交互模式并行请求，最多同时运行 3 个进程。每次都设置 <code>fastMode: true</code>，单独指定 <code>--effort</code>。输入是同一张仿真截图和同一个问题。</p>
<table aria-label="两种模型与三档思考强度的截图测试"><thead><tr>
<th scope="col">模型</th><th scope="col">思考强度</th><th scope="col">请求状态</th><th scope="col">Fast / 速度</th><th scope="col">直至报错</th></tr></thead>
<tbody>{{MAIN}}</tbody></table>
<p class="sub">表中时间从启动客户端到收到错误，包含进程启动与网络等待；没有模型首字、动作或复核时间。各组请求都未返回模型用量明细，不能证明思考档位已实际应用。</p>
<div class="notice"><b>两组对照也失败了。</b> 保持 low 档，分别换回默认系统提示和移除图片。两款模型都仍报错，暂不能将原因归结为图片格式、模型识图能力或思考强度。</div>
<table aria-label="默认提示及纯文字对照"><thead><tr>
<th scope="col">模型</th><th scope="col">对照条件 · low</th><th scope="col">请求状态</th><th scope="col">Fast / 速度</th><th scope="col">直至报错</th></tr></thead>
<tbody>{{CONTROL}}</tbody></table>
<p class="sub">换回默认系统提示时仍使用原图；纯文本对照沿用主测试的简短系统提示，问题为“只回答 11+9 的计算结果”。此前单独测试文字曾得到 OK，但同批文字对照未能复现。</p>
</section>
<section><div class="eyebrow">02　/　输入证据</div>
<h2>第一关：读取基座 X 坐标</h2>
<p>“只返回这张机械臂仿真图下方「基座坐标」中 X 的数值（毫米，保留图中小数）。”</p>
<figure><img src="data:image/jpeg;base64,{{FRAME}}" alt="仿真器起始画面，左侧机械臂和桌面，右侧夹爪视角，下方基座坐标 X 为 447.94 毫米" width="1280" height="828">
<figcaption>输入原图 · 1280 × 828。下方基座坐标的 X 为 <b>447.94 mm</b>，只用于判定返回值。图片中没有预先标出目标或运动路线。</figcaption>
</figure>
<details><summary>查看测试条件与证据来源</summary>
<p>客户端选择 <code>claude-opus-5-6</code> 和 <code>claude-sonnet-5-6</code>，通过 <code>claude -p</code> 输入流式 JSON；禁用工具与会话持久化，使用独立临时目录，关闭自动重试。主测试系统提示为“只根据提供的信息回答。”</p>
<p>本次是 Claude 接入前的检查，未启动 MiniSkydive 动作执行器，也没有向模型提供用户桌面。六组读图和四组对照来自 <code>claude-vision-results.json</code>，检查脚本为 <code>claude_vision_check.py</code>，截图为 <code>tcp-runs/xyz-group/initial.jpg</code>。</p>
<p class="sub">另行排查中，小型纯色 PNG 同样失败；原生接口返回 HTTP 500，兼容接口返回 HTTP 400。这些单独检查不计入表中的 10 次请求。</p>
</details></section>
<section><div class="eyebrow">03　/　速度设置</div>
<h2>调低思考强度和启用 Fast 是两件事</h2>
<div class="panels"><article><h3>本机 MiniSkydive 的 /fast</h3>
<p>这里的快捷指令映射到 <code>low</code>，调节模型推理强度。它不能开通服务商的加速通道，也不能据此确认某次请求使用了加速服务。</p></article>
<article><h3>Claude Code 的 Fast 模式</h3>
<p>需要模型、服务通道和账户权限支持。本批回执从初始化到结束都显示 <code>fast_mode_state: off</code>，且 <code>usage.speed: standard</code>。没有一组能确认为 Fast 实测。</p></article></div>
<p>按测试当日官方文档，Opus 5.6 的 Fast 模式限特定服务渠道（如符合条件的 Google Cloud 环境）；Sonnet 5.6 未列为支持型号。所选模型目录中能看到型号，不能据此判定拥有 Fast 或图像调用权限。</p>
<p class="sub">官方说明（点击才联网）：<a href="https://code.claude.com/docs/en/fast-mode#opus-5-6-and-fast-mode" rel="noreferrer" target="_blank">Claude Code Fast 模式</a>　·　<a href="https://platform.claude.com/docs/en/build-with-claude/fast-mode" rel="noreferrer" target="_blank">Claude API Fast 模式</a></p>
</section>
<section><div class="eyebrow">04　/　恢复后如何比较</div>
<h2>先确认通道，再做黑碗入盘实测</h2>
<p>模型网关提示“客户端存在异常”，要求使用标准 Claude Code 客户端或联系管理员。已使用官方 CLI，但仅凭这条提示无法判断具体触发了哪项策略。</p>
<div class="notice"><b>交给管理员排查：</b> 请确认官方 Claude Code 的非交互带图请求是否受支持、可用的正式视觉接口，以及两个型号各自的 Fast 权限。</div>
<ol>
<li><b>先复核回执。</b> 经管理员确认恢复后，用同一初图重新读取 X；同时核实返回模型、思考档位配置和速度字段。若仅有标准速度，将其单列。</li>
<li><b>再运行隔离基准。</b> 当前桌面应用尚未加入 Claude 模型菜单。已准备 <code>claude_cli_bench.py</code> 与 <code>numeric_bench.py</code> 的独立通道，经官方 CLI 发送截图并沿用 MiniSkydive 运行时；恢复权限后才能得到真实成绩。</li>
<li><b>固定任务条件。</b> 从同一初始场景开始，分点按、拖拽、增量 XYZ、绝对目标四种控制。两款模型各测 low、medium、high；共 24 种组合，每种可用组合至少重复 3 次。每轮最多 28 次决策或 180 秒。只看仿真截图，不提供物体坐标。</li>
<li><b>同时看结果与速度。</b> 验收中央黑碗入白盘、另一只碗未动、夹爪已松开抬起；另记运行时是否正常结束。报告成功率、超时数、成功轮次的总时长中位数、模型首段等待、决策数和复核次数。区分标准与 Fast 回执。</li>
</ol>
<p>已将保存的 GPT 动作按 Claude 的流式格式离线回放。MiniSkydive 处理 11 次决策、1 次复核和 27 条动作记录，正常保存结束截图。另用模拟错误确认：首轮收到 HTTP 500 时不会开始下一次调用。这两项只验证测试工具，不能算作 Claude 的搬运成绩。</p>
<details><summary>查看恢复后单轮复测命令</summary>
<p>在 <code>performance</code> 目录执行。每轮换一个新输出目录。三档均可用 <code>--claude-fast</code> 申请加速，实际速度看回执。</p>
<pre><code>../miniskydive/.venv/bin/python -B numeric_bench.py --code-root ../miniskydive/src \
  --model claude-opus-5-6 --effort low --claude-fast --control numeric \
  --group-xyz --label opus-low --out-dir claude-runs/opus-low</code></pre>
<p>每次模型调用会启动独立 CLI 进程，首段与总耗时包括客户端启动时间。与 GPT 常驻服务的调用耗时不能直接等同。</p>
</details>
<p class="sub">以上为待执行方案。当前没有 Claude 搬运成绩，暂不与 GPT 已完成的仿真轮次排名。</p>
</section>
<footer><span>MiniSkydive　/　Claude 5.6　·　离线报告</span><span>截图与数据已嵌入，无需启动应用</span></footer>
</main></body></html>"""


def build(
    runs_dir: Path, output_path: Path, results_path: Path = DEFAULT_RESULTS
) -> int:
    rows = load_results(results_path)
    frame = load_frame(runs_dir)
    page = (
        HTML.replace("{{MAIN}}", table(rows, "main"))
        .replace("{{CONTROL}}", table(rows, "control"))
        .replace("{{FRAME}}", b64encode(frame).decode("ascii"))
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(page, encoding="utf-8")
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    count = build(args.runs, args.output, args.results)
    print(f"{count} requests → {args.output}")


if __name__ == "__main__":
    main()
