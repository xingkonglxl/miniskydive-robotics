# 离线报告生成器

`performance/` 下的报告生成器用于重建 2026-12-21 至 2026-12-22 的实测报告。仓库只保留生成脚本、模板、实验 ID 和历史判定元数据；原始 `runs`、日志、截图、凭据不随仓库分发。历史失败报告只保留脱敏后的失败摘要（例如 `claude-vision-results.json`），不包含原始模型回执。

报告中的文字、验收结论与部分断言绑定在对应的历史实验上。不要把 `--runs` 指向无关的新实验并期待自动重写结论；新实验应重新整理验收说明和生成器。

## 环境

- `tcp_report.py`、`loop_report.py`、`claude_report.py`：仅使用 Python 3.10+ 标准库。
- `arm_report.py`、`report.py`：生成页面时需要 Pillow，用于把实验截图压缩并内嵌到 HTML。
- `check_html.py`：需要 Playwright 和本机 Google Chrome。
- 若已按仓库说明准备 MiniSkydive 虚拟环境，可从 `performance/` 使用 `../.venv/bin/python`；其他 Python 环境只要具备相应依赖也可运行。

## 增量控制实测：`tcp_report.py`

重建 8 轮主对照与 1 轮绝对目标补测，共 9 轮、76 张内嵌截图。

```sh
cd performance
../.venv/bin/python -B tcp_report.py \
  --runs ../evidence/tcp-runs \
  --output tcp_report.html
```

输入目录 `--runs` 必须包含 `xyz-1/`、`xyz-2/`、`xyz-group/`、`xyz-group-2/`、`drag-1/`、`drag-2/`、`click-1/`、`click-2/` 和 `xyz-target/`。每个轮次目录需要：

- `case.json`：模型为 GPT、`low`、场景 `spatial03`、视口 1280×828、对应控制模式、决策与复核调用、事件和时间戳。
- `action_log.jsonl`：逐条动作记录及执行后状态。
- `initial.jpg`、`final.jpg`：完整 1280×828 截图，HTML 会直接内嵌。
- `action_frames/action_NN.jpg`：配置中每个关键动作阶段对应的截图。

脚本会检查历史记录中的状态、决策/动作数量与关键截图，并在任何一项不符时停止；初始与终态都必须存在实测 `gripperMm`，缺项不会按 80 mm 补齐。`--template` 默认使用同目录的 `tcp_report_template.html`；`--output` 默认写 `performance/tcp_report.html`。模板中的模拟器链接按报告位于 `performance/` 编写，指向 `../skydive-in-robotics/web/index.html?control=axis#sim`。

## 闭环速度对照：`loop_report.py`

重建原版、首轮尝试、最终优化版在点按与拖拽模式下的 6 轮对照，共 36 张截图。

```sh
cd performance
../.venv/bin/python -B loop_report.py \
  --runs ../evidence/loop-speed/runs \
  --output loop-speed/report.html
```

元数据固定在仓库的 `loop-speed/review.json`（轮次顺序、版本与人工验收）和 `loop-speed/changes.json`（优化说明）。`--runs` 必须包含 `review.json` 中引用的 6 个目录，每个目录需要 `case.json`、`initial.jpg`、`final.jpg`、`action_log.jsonl`，以及 `frames` 指定动作对应的 `action_frames/action_NN.jpg`。截图会内嵌到输出页面。

模板为同目录的 `loop_report.html`；`--output` 默认写 `performance/loop-speed/report.html`。

## 模型、推理强度与按键对照：`report.py`

重建 15 组 GPT/DeepSeek、快速/高、点按/拖拽及按键映射对照。

```sh
cd performance
../.venv/bin/python -B report.py \
  --runs ../evidence \
  --output report.html
```

输入根目录需要保留以下结构：

- `matrix/`、`retry/`、`macmap/` 下的 15 个轮次目录；每轮需要 `case.json`、`initial.jpg`、`final.jpg`，有动作记录时再提供 `action_log.jsonl`，并按动作序号提供 `action_frames/action_NN.jpg`。
- `levels.json`：9 档模型与思考强度探针结果。
- `effort-live.png`：推理强度设置页截图。
- `reference/a/00-start.png`、`reference/a/09-final.png`：脚本路线参照图。

输出 HTML 默认写 `performance/report.html`，同时在同目录生成同名 `.json` 摘要（不内嵌截图）。模板固定读取 `report-template.html`。页面需要 Pillow；请把报告输出目录视为本地生成物。

用下面命令检查报告交互、15 组切换、图片解码和 320–1280 px 响应式宽度：

```sh
../.venv/bin/python -B check_html.py --input report.html
```

检查器不会写出截图或其他副产物。

## 单臂与双臂实测对照：`arm_report.py`

用本地运行摘要和人工验收记录生成单臂、双臂对照报告：

```sh
cd performance
../.venv/bin/python -B arm_report.py \
  --runs ../evidence/arm-runs \
  --dual-runs ../evidence/dual-arm-runs \
  --reviews ../evidence/arm-reviews.json \
  --output arm_report.html
```

`--runs` 和 `--dual-runs` 都可省略其一，但至少提供一个；每个轮次位于其下的独立子目录，至少包含 `loop_summary.json`，可再提供 `initial.jpg`、`final.jpg`、`action_log.jsonl`、`initial_get_state.json` 与 `diagnostics.log` 以显示画面、动作和首动计时。`--reviews` 为可选的轮次名到 `{passed, note}` 映射（`passed` 为 `true`、`false` 或 `null`），还可含 `_analysis` 文案；未提供时全部标为待复核。输出路径由 `--output` 指定。

## Claude 5.6 接入检查：`claude_report.py`

重建 6 组读图主测试与 4 组对照测试的历史失败摘要（脱敏元数据，不是原始回执）。

```sh
cd performance
../.venv/bin/python -B claude_report.py \
  --runs ../evidence/tcp-runs \
  --output claude_report.html
```

`--runs` 只需包含 `xyz-group/initial.jpg`。`--results` 默认读取仓库提供的脱敏失败摘要 `claude-vision-results.json`，也可显式传入内容相同的文件；结果文件和输入图均核对 SHA-256，防止把旧结论套到新证据上。该脚本使用标准库重建报告，不启动模型调用或应用。报告默认写到 `performance/claude_report.html`，输入图会内嵌。

## 本机联调工具边界

- `reload.py` 会查找并终止已安装的 macOS MiniSkydive 空闲实例后重新启动；`--gpt` 还会改写本机 `ms.saved.bridgeProfile` 偏好。只应对确认为本仓库的目标环境手动运行。
- `live_settings.py` 会连接 `127.0.0.1:8790`，修改模型档位并向真实会话发送 `/think`、`/fast` 命令，结束时尝试恢复；还会写 `effort-live.png` 和本机持久化偏好。不要把一次未完整恢复的联调视为无副作用。

## 数据边界

原始 `tcp-runs/`、`loop-speed/runs/`、`matrix/`、`retry/`、`macmap/`、`reference/`、模型运行日志和临时截图均应由调用者从独立证据目录传入。不要把本机配置、令牌、个人桌面路径或原始会话日志复制进报告目录；也不要提交这些输入证据。历史生成页面会内嵌截图并包含任务提示词片段，因此 `report.html`、`report.json`、`tcp_report.html`、`claude_report.html` 与 `loop-speed/report.html` 应视为本地生成物，不应随仓库提交。
