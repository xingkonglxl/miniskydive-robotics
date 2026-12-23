# MiniSkydive Robotics Lab

这是 MiniSkydive 与机械臂增量控制仿真器的个人研究仓库，保存两者的上游基线、
本地功能改动、配置和可复现测试工具。仓库按私有备份用途整理，不包含密钥、
登录令牌、模型权重、原始运行截图或个人会话日志。

## 立即体验

> **[下载增强版离线仿真器 ZIP](https://github.com/xingkonglxl/miniskydive-robotics/releases/download/sim-v1/MiniSkydive-Simulator.zip)**
>
> 下载并解压后，双击根目录 `index.html` 打开启动页。离线包无需安装依赖或启动
> 本地服务，包含 7 个单臂和 3 个双臂场景、基座系 XYZ 数值/目标控制、双臂同步、
> 两路/三路相机以及全部本地模型与材质资源。也可以在启动页选择单臂数值专注版、
> 单臂完整版或双臂入口。

上游原版在线入口：

- [单臂仿真（上游原版）](https://619lyz.github.io/skydive-in-robotics/#sim)
- [双臂仿真（上游原版）](https://619lyz.github.io/skydive-in-robotics/dual/)

本私有仓库未开启 GitHub Pages；上面两个在线地址由上游项目托管，不包含本仓库的
增强功能。增强版请下载上面的离线包，或按下文在本地启动。

## 本地启动与直达入口

```bash
python3 -m http.server 8017 --bind 127.0.0.1 --directory skydive-in-robotics/web
```

服务启动后，在本机浏览器打开：

| 入口 | 地址 | 说明 |
| --- | --- | --- |
| 单臂数值专注版 | `http://127.0.0.1:8017/index.html?control=numeric#focus` | `?control=numeric#focus` 直达紧凑数值布局，默认打开桌面取碗场景，适合直接观察两路画面和操作基座 XYZ 输入框。 |
| 单臂数值完整版 | `http://127.0.0.1:8017/index.html?control=numeric#sim` | `?control=numeric#sim` 保留完整页面和场景菜单；先选择任意单臂任务，再直接输入增量或目标坐标。 |
| 单臂拖拽控制 | `http://127.0.0.1:8017/index.html?control=axis#sim` | 完整页面中可用三维控制轴拖动平移和旋转，并可拖动主画面调整视角。 |
| 双臂仿真 | `http://127.0.0.1:8017/dual/index.html` | 选择双臂抬锅、积木堆叠或双色分拣；支持左右独立控制、双臂同步和三路相机。 |

数值面板支持输入相对增量（如 `10 -5 0`）后按回车，也可切换到“目标”输入基座系
绝对坐标。完整控制台 `?control=axis#sim` 另提供每轴 `1/5/10/25/50 mm` 微调按钮与
拖拽控制。`#focus` 会进入更紧凑的专注布局，增大两个相机画面的可见面积；`#sim`
保留完整页面。仅改变布局或使用 `file://` 不会缩短模型推理耗时；要减少往返，可让
MiniSkydive 每轮把点击输入框、输入 XYZ、按回车放在同一段回复中。

## 内置场景

### 单臂：7 个场景

| 场景 | ID | 目标 |
| --- | --- | --- |
| 桌面取碗 | `spatial03` | 将桌面中央的黑碗放到白盘上 |
| 叠碗分离 | `spatial06` | 将白色烤盅上的黑碗取下并放到白盘上 |
| 积木归位 | `block` | 将红色 A 积木放进红色方框内 |
| 饮料收纳 | `can` | 将黄色饮料罐放入蓝绿色收纳篮 |
| 圆环套柱 | `ring` | 将蓝色圆环套到橙色立柱上 |
| 字母叠塔 | `stack` | 将红色 A 积木叠在蓝色 B 积木上 |
| 饮料出篮 | `serve` | 将篮中的黄色饮料罐直立放在紫色圆杯垫上 |

### 双臂：3 个场景

| 场景 | ID | 目标 |
| --- | --- | --- |
| 双臂抬锅 | `lift_pot` | 双爪夹住两侧锅柄，将锅水平抬离桌面 |
| 积木堆叠 | `stack_blocks_two` | 左右臂配合，将绿色积木叠在红色积木上 |
| 双色分拣 | `sort_blocks_two` | 左右臂分别将红色单点积木和绿色双点积木放入对应标记框 |

所有场景都使用本地 MuJoCo WebAssembly 物理与本地材质资源。单臂页面切换场景会重置
机械臂和道具；双臂页面还支持随机布局和同步控制。

## 用 Claude Code / MCP 操作仿真

[Claude Code MCP 使用与验证文档](performance/claude_sim_mcp.md) 介绍如何用本地
stdio MCP 的四个工具操作全部 10 个场景：用 `reset` 选场景，`act` 执行数值增量与
夹爪动作，`observe` 刷新画面，`recall` 对照本轮较早的 1–2 张图。原生 Claude Code
启动器交互选场景时单臂默认 `compact`，指定场景时默认 `metric`，双臂始终为 `raw`。
启动器每次重置限 15 批动作或 180 秒，结束时汇总模型与速度档回执。

[受控 Responses 基准](performance/BENCHMARK.md#受控-responses-闭环) 用同一套仿真工具
比较三种图片历史策略，默认单臂 `compact`、双臂 `raw`。默认 `adaptive` 通常只发送
当前图；模型可在遮挡、多物体难辨或失败复盘时调用 `recall`，带图的动作错误还可
自动附带动作前一帧。`latest` 只发最新图，`full` 重发全部图片，两者都禁用
`recall` 和自动补帧。原生 Claude Code
如何处理历史图片由客户端决定，MCP 不保证相同的压缩策略。

## 目录

- `miniskydive/`：基于 MiG-NJU/MiniSkydive `19013b5` 的桌面端与 Python 运行时。包含本机 GPT/DeepSeek 推理强度设置、GPT 快速闭环、实时帧控制、桌面控制及对应测试。
- `skydive-in-robotics/`：基于 619lyz/skydive-in-robotics `5ec0550` 的浏览器仿真器。包含 7 个单臂与 3 个双臂场景、基座系 XYZ 增量/目标输入、实时坐标回填、单轴微调，以及 `packaging/` 中的离线包构建与验证脚本。
- `performance/`：本地浏览器中的闭环、截图、模型首字、Claude Code MCP 与报告生成工具。详细用法见 `performance/BENCHMARK.md`、`performance/claude_sim_mcp.md` 和 `performance/REPORTS.md`。
- `integrations/valen/`：只监听回环地址的 Responses API 桥接与自测。令牌由本机外部文件提供，仓库不保存真实值。
- `asr-test/transcribe.py`、`verify_installed.py`、`verify_models.py`：本机语音、WebSocket 与模型联调脚本，仅使用合成图片和合成语音。
- `MiniSkydive 语音点击自测.html`：离线语音点击计时页，不调用麦克风或网络。

## MiniSkydive

```bash
cd miniskydive
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
pytest -q -k 'not test_compiled_windows_exe_pe64_headers_and_zero_secrets'
```

启动桌面版或后端前，先在本机配置模型端点，或在应用设置里填写自己的 OpenAI
兼容视觉模型。`config.toml` 中的模型名和回环桥地址属于本机联调配置；仓库不提供
对应凭据。Silero VAD 模型权重不随仓库分发；需要运行 VAD 测试时另装
`silero-vad`（或提供模型路径），例如 `python -m pip install --no-deps silero-vad`。
Windows 安装包构建测试依赖未入库的 `dist/` 产物，默认排除。

### 基准与报告

```bash
cd performance
../miniskydive/.venv/bin/python -m pip install -r requirements.txt
../miniskydive/.venv/bin/python -B sim_bench.py --dry-run --control axis \
  --out-dir /tmp/skydive-smoke
```

基准只加载本地模拟器和隔离的无头 Chrome，模型依据截图输出可见控件上的动作；它
不会操作真实桌面。原始图片与日志留在本机，交付时应通过脚本参数显式提供证据
目录。报告输入要求见 `performance/REPORTS.md`。

### 本机桥接与联调

浮窗中，`/fast` 是低推理强度的快捷键，`/think` 查询当前设置。服务档单独控制：
公司 GPT 会话用 `/speed fast` 请求 `priority`（可能增加用量），`/speed default`
恢复不指定档位，重连后也会恢复。发 `/speed` 可分别查看最近动作和复核的桥接
回执；若显示 `default` 或未确认，不能当作优先档。分流时两阶段的模型名可以不同，
桥接名本身也不能证明底层构建版本。浮窗不会通过 `/deep` 改动全局路由。

`integrations/valen/` 只做 `127.0.0.1` 上的协议转发，模型凭据由上游本机服务
持有。自测只使用临时假服务：

```bash
cd integrations/valen
npm test
```

运行桥接前设置固定的回环端口和本机令牌文件，例如
`VALEN_BRIDGE_PORT=47181` 与 `VALEN_BRIDGE_TOKEN_FILE=/path/to/token`，再执行
`npm start`。`verify_models.py` 会向该桥接发送合成图片；`verify_installed.py`
还要求 MiniSkydive 已登记安装路径并具备本机 SenseVoice、Silero VAD 和 macOS
`say`/`afconvert`。这些脚本不会自动下载模型或写入真实凭据。

## 上游与许可

上游版本与许可证见 `UPSTREAMS.md`。修改保留各上游原有的 `LICENSE` 文件。
