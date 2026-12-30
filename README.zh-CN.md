<div align="center">
  <a href="https://xingkonglxl.github.io/miniskydive-robotics/"><img src="skydive-in-robotics/web/assets/panda-star.webp" width="96" alt="Franka Panda 夹爪夹着一颗黄色星星" /></a>
  <h1>MiniSkydive Robotics Lab</h1>
  <p><a href="README.md">English</a> &nbsp;|&nbsp; <strong>简体中文</strong></p>
  <p><strong>在浏览器里操控机械臂，或让视觉模型根据主相机和腕部画面规划动作。</strong></p>
  <p>
    <strong><a href="https://xingkonglxl.github.io/miniskydive-robotics/">打开在线仿真台 →</a></strong> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/index.html?task=spatial06&amp;control=axis#sim">单臂 · 黑碗放上白盘</a> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/dual/index.html?task=fruit_dispatch">双臂 · 果盘接力</a> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html">原速回放</a>
  </p>
</div>

**50 个单臂任务、60 个双臂任务**，在电脑浏览器中即可手动操作，无需安装、登录或密钥。连接 MiniSkydive 桌面助手后，还能用语音下达指令。

[立即体验](#立即体验) · [视觉双工控制（实验）](#duplex) · [自部署 DeepSeek](#deepseek-local) · [实测报告](performance/results/deepseek-20261229/) · [桌面助手](#miniskydive)

## 实时操作回放

点击预览可直接播放对应录像。下方标注的是从首帧到最后一次动作观测的用时，包含模型等待。录像以 **×1 原速**循环播放，保留片尾复核。

<a id="deepseek-local"></a>

### 自部署 DeepSeek V4.1 Flash (1214) · OFF

| 双臂 · 抬锅 | 双臂 · 载物平衡 |
| :---: | :---: |
| [![双臂夹住两侧锅柄并水平抬锅](docs/previews/deepseek_lift_pot.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=deepseek-local-off-lift_pot-2)<br>**双臂抬锅　5.3 秒** | [![双臂抬起装有玻璃杯和奶盒的托盘](docs/previews/deepseek_tray.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=deepseek-local-off-balanced_tray-1)<br>**同步抬起载物托盘　5.8 秒** |

### GPT-6.3 Astra · low

| 单臂操作 | 双臂协作 |
| :---: | :---: |
| [![单臂 · 横梁架桥](docs/previews/arch_beam.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=arch_beam)<br>**单臂 · 横梁架桥　13.9 秒** | [![双臂 · 腾台换展](docs/previews/stage_clear.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=stage_clear)<br>**双臂 · 腾台换展　43.1 秒** |
| [![单臂 · 黑碗放上白盘](docs/previews/spatial06.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=spatial06)<br>**单臂 · 黑碗放上白盘　28.3 秒** | [![双臂 · 果盘接力](docs/previews/fruit_dispatch.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=fruit_dispatch)<br>**双臂 · 果盘接力　47.3 秒** |
| [![单臂 · 圆环套柱](docs/previews/ring.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=ring)<br>**单臂 · 圆环套柱　22.7 秒** | [![双臂 · 越障搬梁](docs/previews/barrier.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=barrier)<br>**双臂 · 越障搬梁　28.4 秒** |

[十段大图回放](docs/previews/README.md) · [DeepSeek 与 GPT 实测报告](performance/results/deepseek-20261229/closed-loop-summary.md)

回放页使用的录像、封面图，以及 `docs/previews/` 中的预览图采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，
署名 **MiniSkydive Robotics Lab (xingkonglxl)**，来源
[MiniSkydive Robotics Lab](https://github.com/xingkonglxl/miniskydive-robotics)。

## 立即体验

在[仿真主页](https://xingkonglxl.github.io/miniskydive-robotics/)按物体、场景名或目标搜索，也可以直接打开[单臂数值专注版](https://xingkonglxl.github.io/miniskydive-robotics/web/index.html?control=numeric#focus)。
试着在增量框输入 `0 0 10`，按回车让夹爪上移 10 毫米。双臂模式支持独立控制或同步移动，
其中 10 个[非对称协作任务](skydive-in-robotics/docs/dual.md#非对称协作)需要左右臂分工。

[在线回放](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html)支持按模型或臂型筛选、暂停、拖动进度和全屏。
点击「打开原布局」可尝试录像中的任务。物理仿真在浏览器本地运行，需要 WebGL、WebAssembly 和 `DecompressionStream`。

<details>
<summary>可选：下载整个离线包（仿真器 + 全部录像）</summary>

[下载离线版（ZIP）](https://github.com/xingkonglxl/miniskydive-robotics/archive/refs/heads/gh-pages.zip) · [浏览独立站点分支](https://github.com/xingkonglxl/miniskydive-robotics/tree/gh-pages)

解压后双击根目录的 `index.html` 进入任务目录，或直接打开 `web/demos/index.html` 观看录像。
离线包包含 MuJoCo WebAssembly、Three.js、28 种 Kenney CC0 食物模型及其余模型和材质，断网也能运行。

</details>

**语音操作（macOS）**：仿真网页本身不采集声音。打开 [MiniSkydive 桌面助手](miniskydive/README.zh-CN.md#快速开始)，
选择视觉模型和本地语音识别，开启浮窗麦克风。允许屏幕录制后可先演练；
要实际点击和输入，还需授予辅助功能权限并开启「桌面控制」。例如在单臂数值界面说「把夹爪向上移动 10 毫米」。

## 在同一布局换目标

单臂、双臂页面都可以点目标旁的铅笔，输入一句话后按回车。物体、夹持状态和相机保持原位。
修改说明不会自动生成新物体、碰撞体、操作技能或成功判据；目标是否达成仍需看图核对。
要让模型接着执行，在 MCP 会话中明确要求换目标，或在受控基准里重复使用
`--goal`（[连续任务示例](performance/BENCHMARK.md#受控-responses-闭环)）。

## 独立站点部署

GitHub Pages 从 `gh-pages` 分支的根目录发布。根目录的 `index.html` 是任务目录，
`web/` 包含仿真器、录像和依赖。站内使用相对路径，同一份目录也可离线运行。

在仓库根目录构建和验证与独立站点同结构的离线包。构建仅需 Python 3；断网验证还需
Playwright 和 Chrome，请先按[下方说明](#miniskydive)创建根目录 `.venv` 并安装
`performance/requirements.txt`。`check_package.py` 会检查 110 个场景入口、搜索与臂型
筛选、四条主入口、真实动作和录像播放：

```sh
.venv/bin/python skydive-in-robotics/packaging/package_sim.py --output /tmp/MiniSkydive-Simulator.zip
.venv/bin/python skydive-in-robotics/packaging/check_package.py /tmp/MiniSkydive-Simulator.zip
```

更新站点时，将解压后 `MiniSkydive-Simulator/` 中的 `index.html`、`LICENSE.txt`、
`LICENSE-APACHE.txt`、`UPSTREAMS.md` 和整个 `web/` 替换到 `gh-pages` 工作树根目录，核对变更后提交。
保持入口与资源的相对位置。
离线站点默认从 `file://` 读取资源；`web/assets/food.js` 与 `web/licenses/food.txt` 会和其他
模型及许可一并进入包中。

## 本地启动与直达入口

```bash
python3 -m http.server 8017 --bind 127.0.0.1 --directory skydive-in-robotics/web
```

服务启动后，在本机浏览器打开：

| 入口 | 地址 | 说明 |
| --- | --- | --- |
| 单臂数值专注版 | `http://127.0.0.1:8017/index.html?control=numeric#focus` | `?control=numeric#focus` 直达紧凑数值布局，默认打开桌面取碗场景，适合直接观察两路画面和操作基座 XYZ 输入框。 |
| 单臂数值完整版 | `http://127.0.0.1:8017/index.html?control=numeric#sim` | `?control=numeric#sim` 保留完整页面和 50 项场景菜单；先选择任意单臂任务，再直接输入增量或目标坐标。 |
| 单臂拖拽控制 | `http://127.0.0.1:8017/index.html?control=axis#sim` | 完整页面中可用三维控制轴拖动平移和旋转，并可拖动主画面调整视角。 |
| 双臂仿真 | `http://127.0.0.1:8017/dual/index.html` | 左右各有 XYZ 箭头和旋转环，可独立或同步拖动，按住 Shift 微调；也可切换按钮或输入增量。 |

数值面板支持输入相对增量（如 `10 -5 0`）后按回车，也可切换到“目标”输入基座系
绝对坐标。完整控制台 `?control=axis#sim` 另提供每轴 `1/5/10/25/50 mm` 微调按钮与
拖拽控制。`#focus` 会进入更紧凑的专注布局，增大两个相机画面的可见面积；`#sim`
保留完整页面。仅改变布局或使用 `file://` 不会缩短模型推理耗时；要减少往返，可让
MiniSkydive 每轮把点击输入框、输入 XYZ、按回车放在同一段回复中。

单臂菜单可按场景 ID、名称、类别或任务说明搜索，并按类别筛选；打开菜单后搜索框自动获得
焦点，`↑` / `↓` 在匹配项间移动，`Enter` 选择搜索框下的首项，`Esc` 关闭菜单。双臂任务使用
按类别分组的原生下拉框，同样可用键盘选择。地址栏也可用 `?task=<ID>` 直达任意任务，例如
`index.html?task=apple_dish&control=axis#sim` 或 `dual/index.html?task=breakfast`。

## 内置场景

### 单臂：50 个场景

下表前 5 项来自上游 `619lyz/skydive-in-robotics`，字母叠塔、饮料出篮由本仓库新增。

| 场景 | ID | 目标 |
| --- | --- | --- |
| 桌面取碗 | `spatial03` | 将桌面中央的黑碗放到白盘上 |
| 黑碗放上白盘 | `spatial06` | 将白色烤盅上的黑碗取下并放到白盘上 |
| 积木归位 | `block` | 将红色 A 积木放进红色方框内 |
| 饮料收纳 | `can` | 将黄色饮料罐放入蓝绿色收纳篮 |
| 圆环套柱 | `ring` | 将蓝色圆环套到橙色立柱上 |
| 字母叠塔 | `stack` | 将红色 A 积木叠在蓝色 B 积木上 |
| 饮料出篮 | `serve` | 将篮中的黄色饮料罐直立放在紫色圆杯垫上 |

其余 43 项为本仓库新增的参数化桌面任务，包括「鲜果市集」12 项、「厨房餐点」13 项、
「工坊装配」15 项和「日常收纳」3 项。

### 双臂：60 个场景

下表的双臂抬锅、积木堆叠来自同一上游，双色分拣由本仓库新增。

| 场景 | ID | 目标 |
| --- | --- | --- |
| 双臂抬锅 | `lift_pot` | 双爪夹住两侧锅柄，将锅水平抬离桌面 |
| 积木堆叠 | `stack_blocks_two` | 左右臂配合，将绿色积木叠在红色积木上 |
| 双色分拣 | `sort_blocks_two` | 左右臂分别将红色单点积木和绿色双点积木放入对应标记框 |

其余 57 项为本仓库新增的参数化桌面任务，包括「餐厨料理」7 项、「日常收纳」3 项、「桌面整理」1 项、
「装配维护」4 项、「桌面布置」4 项、「堆叠搭建」8 项、「协同搬运」11 项、「中央接力」6 项、
「双臂分拣」3 项和「非对称协作」10 项。
首页目录支持按 ID、名称或目标搜索；在仿真器中选中任务即可查看说明。

仿真使用 Franka Panda，夹爪最大开度为 80 mm。MCP 只操作 XYZ 增量和夹爪，单臂采用基座系，
双臂采用共享世界系。这里的动作和碰撞均为简化仿真，不能直接用于通用真机控制。

所有场景都使用本地 MuJoCo WebAssembly 物理与本地材质资源。上面两张表中的 10 个场景使用各自的模型与
碰撞形状；参数化桌面场景使用 28 种 Kenney Food Kit 2.0 CC0 食物模型和其他本地物件。食物外观
是完整视觉网格，碰撞采用扁底、简化圆柱或盒体等近似几何，桌盘、篮筐、立柱和孔座也使用近似
盒体、圆柱、分段环形凸体或组合体，不能当作精确的 CAD 碰撞模型。单臂页面切换场景会重置
机械臂和道具；双臂页面还支持带种子的随机布局和同步控制。

## 用 Claude Code / MCP 操作仿真

[Claude Code MCP 使用与验证文档](performance/claude_sim_mcp.md) 介绍如何用本地
stdio MCP 的五个工具操作全部 110 个单臂和双臂场景：用 `reset` 选场景，`set_goal` 原地换目标，`act` 执行数值增量与
夹爪动作，`observe` 刷新画面，`recall` 对照本轮较早的 1–2 张图。原生 Claude Code
启动器交互选场景时单臂默认 `compact`，指定场景时默认 `metric`，双臂始终为 `raw`。
启动器每轮目标限 15 批动作或 180 秒，结束时汇总模型与速度档回执。

[受控 Responses 基准](performance/BENCHMARK.md#受控-responses-闭环) 用同一套仿真工具
比较三种图片历史策略，默认单臂 `compact`、双臂 `raw`。默认 `adaptive` 通常只发送
当前图；模型可在遮挡、多物体难辨或失败复盘时调用 `recall`，带图的动作错误还可
自动附带动作前一帧。`latest` 只发最新图，`full` 重发全部图片，两者都禁用
`recall` 和自动补帧。原生 Claude Code
如何处理历史图片由客户端决定，MCP 不保证相同的压缩策略。

<a id="duplex"></a>

### 视觉双工控制（实验）

在本地 Responses 仿真基准中，批末 XYZ 移动初步到位后，模型先看图规划下一步，仿真器同时检查姿态是否稳定。复核通过后才执行新动作；画面明显变化时丢弃这次结果，重新看图。动作仍按顺序执行，一次只发一个模型请求。在线手动操作和桌面语音入口不启用此模式。

按[桌面助手与基准说明](#miniskydive)安装依赖，启动[本地桥接服务](#本机桥接与联调)，然后从仓库根目录运行双臂抬锅：

```bash
.venv/bin/python -B performance/responses_loop_bench.py --scene lift_pot \
  --effort low --duplex --out-dir /tmp/skydive-duplex
```

把 `lift_pot` 换成 `spatial03` 可测试单臂放碗。每次使用新的输出目录；去掉 `--duplex` 即可对照默认串行模式。核对 `verified.jpg` 中的结果，再比较用时。额外复核可能抵消节省的时间，详见[计时方法与实测](performance/BENCHMARK.md#duplex)。

## 隐私与数据边界

- 配置视觉模型后，MiniSkydive 会把用户指令、屏幕截图和必要的对话历史发送到该端点；
  配置了备用模型时，故障转移后的请求会发往备用端点。远程 ASR 和实时语音服务会接收音频。
- 桌面设置把 API 密钥以**明文**保存在本机文件中，不使用系统钥匙串。macOS 写入
  `~/Library/Application Support/Skydive-Agent/credentials.json`，Windows 写入
  `%LOCALAPPDATA%\MiniSkydive\settings.json`，Linux 默认写入 `~/.config/miniskydive/settings.json`。
  更换服务地址后须重新输入密钥；macOS 旧版未绑定服务地址的密钥也需重新输入一次。
- 命令行可用环境变量或 `.env.local` 配置密钥；桥接令牌单独保存在仓库外。
  打包脚本使用仓库中的无凭据模板 `miniskydive/config.example.toml`，不会打包本机的
  `config.toml`、`.env.local` 或桥接令牌。
- `[agent]` 下的 `allow_slow_bash` 默认关闭。显式设为 `true` 后，慢推理/反思阶段的模型可调用 Bash 工具，
  命令以本机当前用户权限执行，没有沙箱隔离。
- 会话历史、屏幕帧与受控基准日志保存在本机配置的 `runs_dir` 或命令指定的
  `--out-dir` 中；独立 MCP 仅在指定 `--record-dir` 时落盘证据。分享前请检查视频、日志
  和证据中的个人信息。

## 目录

- `miniskydive/`：基于 MiG-NJU/MiniSkydive `19013b5` 的桌面端与 Python 运行时，选择性同步至上游主线 [`3c226be`](UPSTREAMS.md)。包含本机 GPT/DeepSeek 推理强度设置、GPT 快速闭环、实时帧控制、桌面控制及对应测试。
- `skydive-in-robotics/`：基于 619lyz/skydive-in-robotics `5ec0550` 的浏览器仿真器。包含 50 个单臂与 60 个双臂离线场景、场景搜索与筛选、任务说明、键盘导航、28 种 Kenney CC0 食物模型、近似桌面碰撞、基座系 XYZ 增量/目标输入、单轴微调，以及 `packaging/` 中的离线包构建与验证脚本。
- `performance/`：本地浏览器中的闭环、截图、模型首字、Claude Code MCP 与报告生成工具。详细用法见 `performance/BENCHMARK.md`、`performance/claude_sim_mcp.md` 和 `performance/REPORTS.md`。
- `integrations/valen/`：只监听回环地址的 Responses API 桥接与自测。令牌由本机外部文件提供，仓库不保存真实值。
- `asr-test/transcribe.py`、`verify_installed.py`、`verify_models.py`：本机语音、WebSocket 与模型联调脚本，仅使用合成图片和合成语音。

## MiniSkydive

本仓库提供修改后的源码，未发布桌面端或 Android 安装包。以下命令都从仓库根目录执行。
Python 测试和基准共用根目录的 `.venv`，需要 Python 3.11+：

```bash
python3 -c 'import sys; assert sys.version_info >= (3, 11), "MiniSkydive requires Python 3.11+"'
python3 -m venv .venv
.venv/bin/python -m pip install -e './miniskydive[dev]'
.venv/bin/python -m pytest -q miniskydive/tests -k 'not test_compiled_windows_exe_pe64_headers_and_zero_secrets'
```

上述测试排除了依赖本地 `miniskydive/dist/` 产物的 Windows 安装包检查。
macOS App 的源码启动脚本单独使用 `miniskydive/.venv`，由安装脚本创建。需 macOS 14+ 和
Xcode Command Line Tools，详见[桌面端说明](miniskydive/README.zh-CN.md#快速开始)。
其他平台见 [Windows](miniskydive/docs/windows.zh-CN.md)、[Linux](miniskydive/docs/linux.zh-CN.md)、[Android](miniskydive/docs/phone.zh-CN.md)。

```bash
./miniskydive/install.sh
./miniskydive/start_app.sh
```

启动桌面版或后端前，先在本机配置模型端点，或在应用设置里填写自己的 OpenAI
兼容视觉模型。默认配置是占位值；可运行
`cp -n miniskydive/.env.example miniskydive/.env.local`，设置
`SKYDIVE_API_BASE_URL`、`SKYDIVE_MODEL` 和 `SKYDIVE_API_TOKEN`。
打包脚本只复制无凭据的 `miniskydive/config.example.toml`；本地开发和临时实验可修改
受 Git 跟踪的 `config.toml`，但请始终把真实密钥放在 `.env.local` 或环境变量中。

默认语音识别在本机运行；源码首次使用时，若无缓存，SenseVoice 会联网下载模型和词表。
Silero VAD 缺失或无法加载时退回能量检测（`energy`），更容易受环境噪声影响。
首次使用不保证离线可用，识别延迟取决于设备与音频。可用
`.venv/bin/python -m pip install --no-deps silero-vad` 为测试环境补装 Silero 权重。

### 基准与报告

```bash
.venv/bin/python -m pip install -r performance/requirements.txt
.venv/bin/python -B performance/sim_bench.py --dry-run --sim-prompt --control axis \
  --out-dir /tmp/skydive-smoke
```

基准需本机安装 Chrome。`--dry-run` 只在隔离的无头浏览器中操作仿真器，不请求模型。
实测会把仿真截图发送到配置的模型服务。原始图片与日志留在本机，交付时应通过脚本参数显式提供证据
目录。报告输入要求见 `performance/REPORTS.md`。

### 本机桥接与联调

浮窗中，`/fast` 是低推理强度的快捷键，`/think` 查询当前设置。服务档单独控制：
桥接的 GPT 会话用 `/speed fast` 请求 `priority`（可能增加用量），`/speed default`
恢复不指定档位，重连后也会恢复。发 `/speed` 可分别查看最近动作和复核的桥接
回执；若显示 `default` 或未确认，不能当作优先档。分流时两阶段的模型名可以不同，
桥接名本身也不能证明底层构建版本。浮窗不会通过 `/deep` 改动全局路由。

`integrations/valen/` 只做 `127.0.0.1` 上的协议转发，模型凭据由上游本机服务
持有。自测只使用临时假服务：

```bash
npm --prefix integrations/valen test
```

桥接是可选功能。macOS 应用、Python 和 Node 启动时读取同一份
`~/.config/miniskydive/bridge.json`（可用 `SKYDIVE_BRIDGE_CONFIG` 指定绝对路径）。
未配置时可使用标准 API，快捷切换按钮不显示。示例（用实际端口和模型 ID 替换）：

```json
{
  "port": 41001,
  "upstream_port": 41002,
  "gpt": "vision-a",
  "deepseek": "vision-b",
  "token_file": "/absolute/path/to/bridge-token"
}
```

`port` 为桥接监听端口，`upstream_port` 对应已运行的本地 `POST /responses` 适配器。
令牌单独保存在仓库外，仅文件所有者可读写（32–4096 个可见 ASCII 字符，权限 600）。
若 DeepSeek 实际回执使用不同的 ID，可加 `deepseek_receipt` 指定唯一允许的别名。
执行 `npm --prefix integrations/valen start`，重启应用后选择 GPT 或 DeepSeek。
命令行后端需在 `miniskydive/.env.local` 中设置 `SKYDIVE_API_BASE_URL=http://127.0.0.1:41001/v1`
及对应 `SKYDIVE_MODEL`；基准直接使用桥接配置。

`verify_models.py` 向该桥接发送合成图片，核对动作与复核阶段的模型回执。
`verify_installed.py` 只校验合成语音到模拟点击的流程，不能确认实际服务档；
需先登记 macOS App 源码安装路径，并准备本地语音模型及 `say`/`afconvert`。

## 上游与许可

上游版本与许可证见 `UPSTREAMS.md`。修改保留各上游原有的 `LICENSE` 文件。
MiniSkydive 选择性同步至上游主线 `3c226be`，具体纳入与排除范围以 `UPSTREAMS.md` 为准；
仿真器新增的 Kenney Food Kit 2.0 食物模型采用 CC0，改编与来源说明见
`skydive-in-robotics/web/licenses/food.txt`。

本仓库新增的原创代码与文档采用 [Apache-2.0](LICENSE)，署名 MiniSkydive Robotics Lab (xingkonglxl)。
`miniskydive/` 的上游导入树及派生文件沿用 Apache-2.0，语音模型和运行时另见[第三方声明](miniskydive/THIRD_PARTY_NOTICES.md)。
`skydive-in-robotics/` 的上游导入树及派生文件沿用 MIT，第三方素材见 [web/licenses/](skydive-in-robotics/web/licenses/)。
各上游、第三方组件和素材继续遵循各自原有条款；媒体署名与完整许可边界见 [`UPSTREAMS.md`](UPSTREAMS.md)。
