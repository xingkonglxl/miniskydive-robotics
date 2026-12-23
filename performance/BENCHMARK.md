# 仿真基准与离线回放

`sim_bench.py`、`loop_bench.py` 和 `numeric_bench.py` 复用 MiniSkydive 的
`SkyDiveRuntime`，在独立无头 Chrome 中操作 `skydive-in-robotics/web` 的机器人
仿真页面。当前包含 7 个单臂场景和 3 个双臂场景。模型依据页面截图选择坐标，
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
配置。运行 GPT 或 DeepSeek 实测前需启动本地 ValenBridge 服务（端口 47181）。
每次使用新的输出目录，保留之前的测试记录。

## 冒烟检查

不连接模型，只验证浏览器、页面路由、安全边界、短系统提示和一次可见控件动作：

```bash
.venv/bin/python performance/sim_bench.py --dry-run --sim-prompt --control axis \
  --out-dir /tmp/skydive-smoke
```

预期返回码为 0，终端 JSON 中 `dry_smoke.passed` 为 `true`。

## 三个入口

`sim_bench.py` 运行单个 GPT/DeepSeek 场景。它优先读取
`performance/web-cache/` 与 `performance/robot-page.html` 的离线页面快照；
快照不存在时，直接以仓库根目录的 `skydive-in-robotics/web` 为页面根目录。
页面请求全部被本地拦截，不访问公网。

```bash
.venv/bin/python performance/sim_bench.py \
  --model gpt-6.3-astra --effort low --control button \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-button
```

`loop_bench.py` 指定被测量代码树，比较不同 runtime 或客户端版本的闭环耗时：

```bash
.venv/bin/python performance/loop_bench.py \
  --code-root miniskydive/src --label after \
  --model gpt-6.3-astra --effort low --control axis \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-loop
```

`numeric_bench.py` 默认启动本地 HTTP 服务，加载
仓库根目录的 `skydive-in-robotics/web`。以下示例使用默认单臂场景 `spatial03`，
在数值模式下只允许操作坐标输入区和夹爪控件：

```bash
.venv/bin/python performance/numeric_bench.py \
  --code-root miniskydive/src --label numeric-batch \
  --model gpt-6.3-astra --effort low --control numeric --scene spatial03 \
  --compact-ui --batch-xyz --sim-prompt \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-numeric
```

### 场景与选项

单臂场景为 `spatial03`、`spatial06`、`block`、`can`、`ring`、
`stack`、`serve`；双臂场景为 `lift_pot`、`stack_blocks_two`、
`sort_blocks_two`。双臂示例：

```bash
.venv/bin/python performance/numeric_bench.py \
  --code-root miniskydive/src --label dual-lift \
  --model gpt-6.3-astra --effort low --control numeric --scene lift_pot \
  --sim-prompt --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-dual
```

双臂模式允许操作左右臂 XYZ 增量、夹爪按钮、双臂同步开关及世界系／工具系选择。
关闭同步时可独立控制每侧，打开后一次操作同步送到两臂。世界系按同一方向移动，
工具系则以各自夹爪为参照。抬锅必须保持夹紧，分拣和堆叠要松爪退开。双臂只支持
`--control numeric`，且不能叠加单臂精简布局、批量或坐标提示选项。

- `--scene`：选择上述 10 个场景之一。
- `--sim-prompt`：把内置操作说明放入仿真系统提示，避免每轮在目标里重复整段说明。
  任务本身保持用户输入，复盘时分别查看 `case.json` 中的 `model_input` 和 `sim_instructions`。
- `--compact-ui`：单臂数值模式使用更大相机和精简控件，进入 `?control=numeric#sim`
  后切换至 `#focus`；点击夹爪后数值框自动重新聚焦。
- `--batch-xyz`：提示模型把同一阶段可安全连续执行的相邻增量合并到一轮；仍须在
  抓取、抬起、释放和结束等关键节点查看新截图。
- `--group-xyz`／`--target-xyz`：分别使用每轮一次增量移动或基座系绝对目标。
  这两项与 `--batch-xyz` 三选一，均限单臂数值模式。
- `--web-root PATH`：覆盖仿真页面目录。

Claude 型号需要同目录的 `claude_cli_bench.py`，沿用官方 Claude Code CLI 并读取
本机 `user` 设置；只有网关放行非交互带图请求时才会产生有效结果。结果同时记录
`fast_requested` 与网关实际返回的 `fast_mode_state`、`speed`，避免把标准模式
误报成 Fast。需要由原生 Claude Code 自主看图调度工具时，使用
[Claude Code MCP](claude_sim_mcp.md)，它能访问同一组 7 个单臂和 3 个双臂场景。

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

## 结果与验收

每轮输出目录包含 `case.json`、`action_log.jsonl`、`action_frames/`、
`model_frames/`、`initial.jpg`、`final.jpg`、`diagnostics.log`，循环对比还会写
`loop_summary.json`。成功与否以终图和动作日志人工验收为准，模型自报
`done` 不等于完成。测量在网页仿真中进行，不等价于真实 macOS 桌面输入或实体
机械臂延迟。
