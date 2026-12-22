# MiniSkydive Robotics Lab

这是 MiniSkydive 与机械臂增量控制仿真器的个人研究仓库，保存两者的上游基线、
本地功能改动、配置和可复现测试工具。仓库按私有备份用途整理，不包含密钥、
登录令牌、模型权重、原始运行截图或个人会话日志。

## 目录

- `miniskydive/`：基于 MiG-NJU/MiniSkydive `19013b5` 的桌面端与 Python 运行时。包含本机 GPT/DeepSeek 推理强度设置、GPT 快速闭环、实时帧控制、桌面控制及对应测试。
- `skydive-in-robotics/`：基于 619lyz/skydive-in-robotics `5ec0550` 的浏览器仿真器。拖拽页新增基座系 XYZ 增量/目标输入、实时坐标回填、单轴微调和输入校验。
- `performance/`：本地浏览器中的闭环、截图、模型首字与报告生成工具。详细用法见 `performance/BENCHMARK.md` 和 `performance/REPORTS.md`。
- `integrations/valen/`：只监听回环地址的 Responses API 桥接与自测。令牌由本机外部文件提供，仓库不保存真实值。
- `asr-test/transcribe.py`、`verify_installed.py`、`verify_models.py`：本机语音、WebSocket 与模型联调脚本，仅使用合成图片和合成语音。
- `MiniSkydive 语音点击自测.html`：离线语音点击计时页，不调用麦克风或网络。

## 快速使用

### 机械臂仿真器

```bash
python3 -m http.server 8017 --bind 127.0.0.1 --directory skydive-in-robotics/web
```

打开 `http://127.0.0.1:8017/index.html?control=axis#sim`。基座坐标面板支持三种输入方式：

- 输入相对增量，如 `10 -5 0`，按回车应用。
- 切换到“目标”，输入基座系绝对坐标并移动。
- 使用每轴 `1/5/10/25/50 mm` 微调按钮，或回到拖拽控制。

`#focus` 会进入更紧凑的专注布局，增大两个相机画面的可见面积；`#sim` 保留完整页面。
仅改变布局或使用 `file://` 不会缩短模型耗时；要减少往返，可让 MiniSkydive 每轮把
点击输入框、输入 XYZ、按回车放在同一段回复中。

### MiniSkydive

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
