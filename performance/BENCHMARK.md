# 仿真基准与离线回放

`sim_bench.py`、`loop_bench.py` 和 `numeric_bench.py` 复用 MiniSkydive 的
`SkyDiveRuntime`，在独立无头 Chrome 中操作 `skydive-in-robotics/web` 的机器人
仿真页面。当前场景目录包含 50 个单臂场景和 60 个双臂场景，任务 ID、标题、
分类和指令统一来自 `skydive-in-robotics/web/src/catalog.js`。模型依据页面截图选择坐标，
执行器只接受当前模式允许的网页控件；不调用系统鼠标、剪贴板、终端或应用。

## 环境

需要 Python 3.11+ 和本机 Google Chrome。MiniSkydive 的依赖来自
`miniskydive/pyproject.toml`，基准额外依赖见 `requirements.txt`。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ./miniskydive
.venv/bin/python -m pip install -r performance/requirements.txt
```

Playwright 使用本机安装的 Chrome（`channel="chrome"`），无需另外写入浏览器
配置。运行 GPT 或 DeepSeek 实测前需启动[本地桥接服务](../README.zh-CN.md#本机桥接与联调)，默认选择配置的 GPT，可用 `--model` 指定配置中的具体 ID。
每次使用新的输出目录，保留之前的测试记录。

## 冒烟检查

不连接模型，只验证浏览器、页面路由、安全边界、短系统提示和一次可见控件动作：

```bash
.venv/bin/python performance/sim_bench.py --dry-run --sim-prompt --control axis \
  --out-dir /tmp/skydive-smoke
```

预期返回码为 0，终端 JSON 中 `dry_smoke.passed` 为 `true`。

## 三个 GUI 基准入口

`sim_bench.py` 运行固定的 `spatial03` 单场景历史基准。它和 `browser_case.py` 共用同一条
Playwright 路由：`https://simulator.invalid/miniskydive-robotics/web/#sim` 是测试地址，
页面资源只从仓库的 `skydive-in-robotics/web` 读取，不使用旧快照。其他来源和缺失文件的请求会被拦下。
页面离线加载；除 `--dry-run` 外，模型推理仍需连接所配置的服务。

```bash
.venv/bin/python performance/sim_bench.py \
  --effort low --control button \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-button
```

`loop_bench.py` 同样固定 `spatial03`，用于指定被测量代码树，比较不同 runtime 或客户端版本的闭环耗时：

```bash
.venv/bin/python performance/loop_bench.py \
  --code-root miniskydive/src --label after \
  --effort low --control axis \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-loop
```

`numeric_bench.py` 默认启动本地 HTTP 服务，加载
仓库根目录的 `skydive-in-robotics/web`。以下示例使用默认单臂场景 `spatial03`，
在数值模式下只允许操作坐标输入区和夹爪控件；需要切换场景、臂型或目标时使用此入口：

```bash
.venv/bin/python performance/numeric_bench.py \
  --code-root miniskydive/src --label numeric-batch \
  --effort low --control numeric --scene spatial03 \
  --compact-ui --batch-xyz --sim-prompt \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-numeric
```

### 场景与选项

`--scene` 接受场景目录 `single` 或 `dual` 数组中的任一 `id`，已有场景的 ID 保持不变。
运行 `.venv/bin/python performance/launch_claude_sim.py --list-scenes`
可查看每个 ID 对应的任务，无需安装 Claude。双臂示例：

```bash
.venv/bin/python performance/numeric_bench.py \
  --code-root miniskydive/src --label dual-lift \
  --effort low --control numeric --scene lift_pot \
  --sim-prompt --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-dual
```

双臂模式允许操作左右臂 XYZ 增量、夹爪按钮、双臂同步开关及世界系／工具系选择。
关闭同步时可独立控制每侧，打开后一次操作同步送到两臂。世界系按同一方向移动，
工具系则以各自夹爪为参照。场景目录中以 `"hold": true` 标记的原始持物保持任务在未覆盖策略时须
保持夹紧；自定义目标应按任务语义选择保持或释放。双臂只支持 `--control numeric`，且不能叠加
单臂精简布局、批量或坐标提示选项。

- `--scene`：选择场景目录中的任一单臂或双臂场景。
- `--sim-prompt`：把内置操作说明放入仿真系统提示，避免每轮在目标里重复整段说明。
  任务本身保持用户输入，复盘时分别查看 `case.json` 中的 `model_input` 和 `sim_instructions`。
- `--goal`：覆盖当前固定布局的自然语言目标，不改动物体坐标、场景或机械臂初始位姿；省略时使用场景目录中的默认目标。
- `--compact-ui`：单臂数值模式使用更大相机和精简控件，进入 `?task=spatial03&control=numeric#sim`
  后切换至 `#focus`；点击夹爪后数值框自动重新聚焦。
- `--batch-xyz`：提示模型把同一阶段可安全连续执行的相邻增量合并到一轮；仍须在
  抓取、抬起、释放和结束等关键节点查看新截图。
- `--group-xyz`／`--target-xyz`：分别使用每轮一次增量移动或基座系绝对目标。
  这两项与 `--batch-xyz` 三选一，均限单臂数值模式。
- `--web-root PATH`：覆盖仿真页面目录；场景 ID、臂型、默认目标和完成策略都从
  `PATH/src/catalog.js` 读取。单臂从 `PATH/index.html` 启动，双臂从 `PATH/dual/index.html` 启动。

Claude 型号需要同目录的 `claude_cli_bench.py`，沿用官方 Claude Code CLI 并读取
本机 `user` 设置；只有网关放行非交互带图请求时才会产生有效结果。结果同时记录
`fast_requested` 与网关实际返回的 `fast_mode_state`、`speed`，避免把标准模式
误报成 Fast。需要由原生 Claude Code 自主看图调度工具时，使用
[Claude Code MCP](claude_sim_mcp.md)，它读取同一份 50＋60 场景目录。

## 受控 Responses 闭环

`performance/responses_loop_bench.py` 通过本地桥接请求视觉模型。
脚本先用 [MCP 仿真工具](claude_sim_mcp.md#调用约定) 初始化场景，把当前目标和首帧一起发给模型。
模型可以调用 `observe`、`act` 和自适应模式下的 `recall`。工具操作浏览器里的可见控件，模型不需要
选择屏幕坐标。这里测的是工具调用闭环，不能代替 MiniSkydive 的 GUI 基准。

```bash
.venv/bin/python -B performance/responses_loop_bench.py \
  --scene spatial03 --history adaptive --effort low \
  --out-dir /tmp/skydive-responses
```

`--scene` 支持场景目录中的任一场景。单臂图像默认 `--view compact`，双臂固定为 `raw`。
省略 `--goal` 时用目录目标；传入一次可改做另一件事，多次传入则依次在同一张桌面执行：

```bash
.venv/bin/python -B performance/responses_loop_bench.py \
  --scene apple_dish --goal '夹起红苹果并保持悬空' \
  --goal '把夹着的苹果放在白色餐盘里，松开后退开' \
  --out-dir /tmp/skydive-apple
```

只有脚本能调用 `reset`（首轮）和 `set_goal`（后续轮）。换目标时保留相机、机械臂与夹持状态，
清空已发送的文字和图像历史，旧帧失效。每个目标从自己的首帧起限 15 批动作或 180 秒。
多目标的证据与报告分存于 `round-01/`、`round-02/` 等目录。模型给出末答不保证目标达成，须看图核对。
受控 Responses 闭环的自定义目标可用 `--keep-closed` 或 `--release` 明确保持夹紧或释放；
两项仅在单目标运行时允许，上述数值基准脚本不接受这两个选项。

单臂可用 `--ui-mode focus` 隐藏完整工作台（默认 `full`）；界面控件等待上限由
`--ui-timeout`（1–30000 毫秒，默认 5000）控制。
模型、推理强度与服务档以响应回执为准；`--tier` 只适用于 GPT 路由。
实际模型与请求不一致、末答为空或最终复核截图失败都会以非零状态退出。
每次运行都要指定尚不存在的输出目录。

三种 `--history` 策略都保留文字回执，只改变发送的图片和可用的回看功能：

| 策略 | 常规请求中的图片 | 额外回看 |
| --- | --- | --- |
| `adaptive`（默认） | 当前图 | 模型可调用 `recall`；带新图的动作错误可自动补帧 |
| `latest` | 当前图 | 禁用 `recall` 和自动补帧 |
| `full` | 全部历史图及当前图 | 禁用 `recall` 和自动补帧 |

在 `adaptive` 下，模型可因遮挡（`occlusion`）、多物体难辨（`multiple_objects`）
或失败复盘（`failure_review`）请求 1–2 张旧图。若 `act` 报错且返回新图，工具会
直接在新图前附上动作前一帧（`auto_review`），无需再发一次请求来调取旧图。
主动回看和自动补帧每轮合计最多 6 次，均不另计动作批次。原生 Claude Code 自行
管理图片历史，MCP 无法保证它也按上述策略压缩请求。

<a id="duplex"></a>

### 视觉双工控制（实验）

在本地运行上面的 Responses 基准，加 `--duplex` 启用。单臂可用 `spatial03`，双臂可用
`lift_pot`。去掉开关并更换输出目录即可对照默认串行模式。

```bash
.venv/bin/python -B performance/responses_loop_bench.py --scene lift_pot \
  --effort low --duplex --out-dir /tmp/skydive-duplex
```

双工发生在仿真反馈与模型推理之间。批末 XYZ 到位并平稳一轮（约 50 ms）后，
模型先看图规划，浏览器同时执行下文的完整稳定检查，随后约每 100 ms 复查姿态。
模型返回后再拍图核对，若出现明显变化就丢弃这次动作或末答，重新观察。
场景、目标变更或并行确认超时会中止试验。批内动作和夹爪开合始终串行。
一次只发一个推理请求。此开关只作用于本地仿真基准，普通网页和桌面语音入口不启用。

`summary.json` 的 `speculations`、`discarded` 记录提前推理和作废次数。
`stages_ms.overlap` 是模型请求和稳定确认的时间交集；`confirmation` 已计入
`robot_stable_wait`，`recheck` 已计入 `screenshot_capture`。提前截图不代表动作已经确认：
比较速度时用 `wall_ms` 减去首次工具的 `elapsed_ms`，并核对 `verified.jpg`。
模型返回极快、物体晃动或需要重新观察时，额外检查可能让总时间变长。

**2026-12-30 调度对照**：在 Chrome 中回放同一组 4 批动作，每组交替执行 3 对，
共 24 次。用固定响应延迟代替模型，表中为每对「串行时间 − 双工时间」的中位数，正值表示节省时间。

| 场景 | 每次请求等待 550 ms | 无额外等待 |
| --- | ---: | ---: |
| 单臂放碗 `spatial03` | +491 ms | −367 ms |
| 双臂抬锅 `lift_pot` | +537 ms | −351 ms |

真实 GPT-6.3 Astra low 另做对照。最后一轮放碗、抬锅、夹柠檬依次节省 3.45 秒、
4.63 秒、−2.41 秒，其中抬锅动作从 4 批变成 2 批。前一轮抬锅则多用 10.31 秒。
模型等待和决策次数的变化大于重叠时间，单轮差值不能当作稳定加速幅度。

### 实时操作回放

[自部署 DeepSeek V4.1 Flash (1214) · OFF](../skydive-in-robotics/web/demos/index.html?model=deepseek&all=1)
的 8 条录像以原速呈现从观察到执行的完整过程。单臂夹起苹果、柠檬、鸡蛋、橙色齿轮与双臂抬托盘采用自定义目标，两次双臂抬锅采用目录目标。

录像保留完整界面（`full`）和模型等待。历史策略为 `adaptive`，单臂使用 `compact` 视图，
双臂使用 `raw`。动作段从首帧计至末次观测回执，7 条为 3.1–6.1 秒；
橙色齿轮一例包含 3 次回看和多次修正，用时 20.9 秒。完整片长另含 4 秒保持复核。
[实验说明](results/deepseek-20261229/README.md)列出请求配置、补录分布和 19 次正式闭环试验的统计方法。

## 稳定等待

单臂页面的接触抖动会频繁刷新修订号，双臂页面的修订号则只统计接受的命令与场景变更。
因此基准在点击、拖拽或回车后约每 50 ms 读取一次机械臂反馈。以同一观察窗口的起点
为基准，每只手臂的 TCP 位移须 ≤ 0.1 mm、七关节角度差的欧氏范数 ≤ 0.02°、
夹爪开度变化 ≤ 0.08 mm，连续保持至少 180 ms 才视为稳定。任何一项超过阈值
就重新计时。等待上限为数值回车 4.5 s、点击 3.5 s、拖拽 4.0 s；
超时会记录 `动作未稳定，请核对下一帧`。机械臂稳定不能证明物体已落稳，仍需看图验收。

## 测量口径

`loop_summary.json` 会把传输耗时、页面执行和截图等待分开记录：

- `fast_call_elapsed_ms`：每次快速动作模型请求的端到端耗时，另以
  `fast_provider_ttft_ms` 记录网关提供方首 token 时间（有值时）。
- `reflection_elapsed_ms`：独立反思请求耗时。
- `post_action_to_frame_log_ms` 与 `post_action_to_frame_ts_ms`：从本轮最后一个
  非终端动作的结束时间，到动作后截图事件及截图时间戳的等待；同一轮包含“点击、
  输入、回车”三条命令时只统计最后一次，避免重复计数。
- `sent_images_per_call`：换算到实际发请求格式后，每次调用携带的图片数量。
- `metrics.actions` 与 `action_log.jsonl`：记录真实提交给网页执行器的动作；
  被策略拒绝的点击、输入和拖拽会留下 `ok: false` 及原因。

受控 Responses 基准在 `summary.json` 汇总耗时，在 `stats.jsonl` 记录每个请求与工具调用：

- `wall_ms` 从进入闭环到循环结束，包含首个模型请求、浏览器启动及重置、各批动作、
  本地处理和末答（如有）。`first_frame_to_last_frame_ms` 仅覆盖本轮首帧到末次新图，
  不含首图之前和末图之后的耗时。
- `wall_ms` 之外分两段：延后复核和关闭浏览器。复核时从末次观测起补足 2 秒
  （目录 `"hold": true` 且未覆盖策略，或显式 `--keep-closed` 时为 4 秒），再截图。`verification.elapsed_ms` 包括实际补等（`wait_ms`）
  和截图及写入（`capture_ms`）。`close_ms` 仅计关闭浏览器。`end_wall_ms` 从闭环
  开始计至关闭结束，已包含上述两段。
- `stages_ms.model_api_total` 包含末答请求。每次请求的 `first_output_ms` 是从发请求
  到首段非空文本或工具参数的等待，区别于首个流事件、推理片段和参数完成时间。
  首段之后的时间仍属于 API 耗时。缺少首段事件时，不能把等待当作零。
- `tool_wall_ms` 是一次工具调用的实际耗时，`stable_ms` 和 `capture_ms` 是其中的
  机械臂稳定等待和截图耗时。按工具或按阶段拆分时，不要把子项再加到总计上。

## 结果与验收

GUI 基准的输出目录包含 `case.json`、`action_log.jsonl`、`action_frames/`、
`model_frames/`、`initial.jpg`、`final.jpg`、`diagnostics.log`，循环对比还会写
`loop_summary.json`。成功与否以终图和动作日志人工验收为准，模型自报
`done` 不等于完成。测量在网页仿真中进行，不等价于真实 macOS 桌面输入或实体
机械臂延迟。

受控 Responses 基准使用独立的输出格式。除计时文件外，`evidence/actions.jsonl`
记录带图动作和对应 JPEG，成功调用 `recall` 时才生成 `evidence/recalls.jsonl`。
自动补帧记在相应的 `act` 回执中。用 `stats.jsonl` 的 `tool.auto_review` 和
`auto_review_order` 对照下一条 `model_request` 的 `wire_frames`，确认实际发送的帧与顺序。
有末答时写入 `final_answer.txt`。延后复核保存 `verified.jpg` 和 `final_state.json`。
对照复核图、动作记录与关键帧
人工判定，不能仅凭 `finish` 或模型自报判通过。持物保持任务需保持夹紧，放置类任务要松爪退离。

## 离线回归

在仓库根目录检查受控 Responses 的图片历史策略，无需外部模型：

```bash
.venv/bin/python -B performance/check_responses_loop.py
```

MCP 工具与真实 Chrome 的完整回归仍见
[Claude Code MCP 文档](claude_sim_mcp.md#离线验证)。
