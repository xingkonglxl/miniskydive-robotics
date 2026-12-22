# 仿真基准与离线回放

`sim_bench.py`、`loop_bench.py` 和 `numeric_bench.py` 复用 MiniSkydive 的
`SkyDiveRuntime`，在独立无头 Chrome 中操作 `skydive-in-robotics/web` 的机器人
仿真页面。模型依据页面截图选择坐标，执行器只接受当前模式允许的网页控件；
不调用系统鼠标、剪贴板、终端或应用。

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

不连接模型，只验证浏览器、页面路由、安全边界和一次可见控件动作：

```bash
.venv/bin/python performance/sim_bench.py --dry-run --control axis \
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
仓库根目录的 `skydive-in-robotics/web`，并仅允许数值输入区与夹爪控件：

```bash
.venv/bin/python performance/numeric_bench.py \
  --code-root miniskydive/src --label numeric-group \
  --model gpt-6.3-astra --effort low --control numeric --group-xyz \
  --max-steps 28 --max-seconds 180 --out-dir /tmp/skydive-numeric
```

改用绝对目标坐标时，把 `--group-xyz` 换成 `--target-xyz`；可用
`--web-root PATH` 覆盖仿真页面目录。Claude 型号需要同目录的
`claude_cli_bench.py`，沿用官方 Claude Code CLI；只有网关放行非交互带图请求
时才会产生有效结果。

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
