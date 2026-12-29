# MiniSkydive Robotics Lab

Control one or two simulated arms in your browser, or let MiniSkydive use the camera views and on-screen controls.

在浏览器里手动操控单臂或双臂，也可以让 MiniSkydive 看相机画面、用屏幕控件完成任务。

**[Project home · 项目首页](https://github.com/xingkonglxl/miniskydive-robotics)** · [Guide · 操作指南](docs/guide.zh-CN.md) · [Feedback · 问题反馈](https://github.com/xingkonglxl/miniskydive-robotics/issues/new) · [Replays · 实时回放](../README.md#实时操作回放) · [Changelog · 更新日志](CHANGELOG.md)

## Simulator demos · 仿真演示

Open `web/demos/index.html` locally to browse 28 real-time recordings by model and arm type. The eight self-hosted DeepSeek V4.1 Flash (1214) · OFF runs show both single-arm grasps and coordinated lifts. Seven action sequences take 3.1–6.1 seconds. The 20.9-second gear lift shows how the model corrects its approach.

在本地打开 `web/demos/index.html`，按模型和臂型浏览 28 条原速录像。自部署 DeepSeek V4.1 Flash (1214) · OFF 的 8 条录像覆盖单臂抓取和双臂协同抬升，7 条动作段用时 3.1–6.1 秒。橙色齿轮用时 20.9 秒，可以看到模型如何多次修正抓取位置。

The two GIFs below run at 3× speed. 下方两张动图以 3 倍速展示主视角、腕部相机和操控台。

| Bowl on plate · 黑碗放上白盘 | Ring on peg · 圆环套入立柱 |
| :---: | :---: |
| ![The gripper moves the black bowl onto the white plate · 夹爪将黑碗放到白盘上](docs/demos/bowl-on-plate.gif) | ![The gripper lowers the blue ring over the peg · 夹爪将蓝色圆环套入立柱](docs/demos/ring-on-peg.gif) |

## Try it · 开始实验

Follow the [offline setup instructions · 离线体验说明](../README.md#立即体验). Extract the archive and open its root `index.html` on a computer. 在电脑上解压离线包，双击根目录的 `index.html` 进入任务目录。

Both simulators run MuJoCo locally in WebAssembly. Three.js renders the camera views. 浏览器在本地运行 MuJoCo 仿真，Three.js 渲染相机画面。手动操作无需启动 [MiniSkydive 桌面助手](../README.md#miniskydive)。

The offline launcher lists 50 single-arm and 50 dual-arm tasks. Search by scene ID, title, category or instruction, filter by arm type, and read each task goal before opening it. 离线目录列出 50 个单臂和 50 个双臂任务，可按场景 ID、名称、类别或指令搜索，按臂型筛选，并在进入前阅读任务目标。

### [Dual arms · 双臂仿真](docs/dual.md)

Open `web/dual/index.html` locally for 50 tasks grouped in the task menu. The original three exercises remain available: pot lifting, block stacking, and [two-color sorting](docs/dual-scenes.zh-CN.md). The selected task's instruction is shown above the cameras. Use the main view to watch both arms and each wrist view to check its gripper. Enable **双臂同步** to move both arms together. Press Esc to unlink them.

打开本地 `web/dual/index.html`，任务下拉框按类别提供 50 项练习，原有双臂抬锅、积木堆叠和[双色分拣](docs/dual-scenes.zh-CN.md)三项完整保留。选中任务后，其说明会显示在画面上方。用主视角观察双臂配合，用左右腕相机分别对准夹爪。默认独立控制，开启「双臂同步」后可同时移动或开合，按 Esc 取消同步。任务下拉框使用浏览器原生键盘选择。[操作示例与 JavaScript 接口 · Dual-arm guide](docs/dual.md)

Drag the arrows or rotation rings on either side, switch to buttons, or enter XYZ values. Use the pencil to edit the goal without resetting the scene. The [pot lift replay](web/demos/lift_pot.mp4?raw=true) shows XYZ numeric input and gripper controls.

两臂各有平移箭头与旋转环，支持同步拖动、Shift 精细控制、按钮和数值输入。点击目标旁的铅笔即可原地换目标。[双臂抬锅回放](web/demos/lift_pot.mp4?raw=true)展示了如何通过 XYZ 数值输入框与夹爪按钮操作。

### [Single arm · 单臂仿真](docs/guide.zh-CN.md#单臂仿真)

Open `web/index.html` locally and select **单臂仿真**, press Enter, or press Esc. The scene menu contains 50 tasks and preserves the original seven: two bowl tasks, block placement, can storage, ring placement, letter-block stacking, and drink serving. Search covers scene IDs, titles, categories and instructions, and a category filter narrows the list. Opening the menu focuses search; `↑` / `↓` move through visible tasks, Enter in search opens the first match, and Esc closes the menu. Selecting a task shows its instruction above the camera. The end-effector controls start open and the joint controls start collapsed.

打开本地 `web/index.html`，选择「单臂仿真」、按 Enter 或按 Esc。左上角场景菜单包含 50 项任务，原有桌面取碗、叠碗分离、积木归位、饮料收纳、圆环套柱、字母叠塔和饮料出篮七项完整保留。菜单可按场景 ID、名称、类别或任务说明搜索，并用类别下拉框筛选；打开后自动聚焦搜索框，`↑` / `↓` 在可见任务间移动，在搜索框按 Enter 打开首个匹配项，Esc 关闭菜单。选中任务后，画面上方会显示任务说明。默认展开六维末端增量，收起关节角控制。[操作与接口指南](docs/guide.zh-CN.md) · [逆运动学与观测边界](docs/kinematics.zh-CN.md)

[![Franka Panda with main and wrist cameras and end-effector controls · 主视角、腕部相机与独立操控区](docs/preview.png)](docs/guide.zh-CN.md#单臂仿真)

| Mode · 模式 | Controls · 操作 | Feedback · 反馈 |
| --- | --- | --- |
| Drag · 拖拽控制 | Drag XYZ arrows or rotation rings. Use **精细** for smaller motions. 拖动箭头平移，拖动圆环旋转，选「精细」微调。 | Cameras, base-frame XYZ and gripper width. 主视角、腕部相机、基座系实时坐标与夹爪开度。 |
| Buttons · 按钮控制 | Adjust seven joints or six end-effector increments. Click a step size or type a custom value. Hold to repeat or press multiple buttons at once on a touchscreen. 用眼睛图标切换面板。点选步长或直接输入数值，支持长按和多点同时按压。 | Cameras, joint angles, tool pose and gripper width. 两路画面、关节角、末端位姿和夹爪开度。 |

### [Single-arm focus mode · 单臂简约模式](../README.md#本地启动与直达入口)

For MiniSkydive tests, select **进入简约模式** in the simulator prompt. To pick a task and controls first, dismiss the prompt and click **简约模式** in the toolbar when ready. Only the two camera views and active controls remain. Drag the main view to rotate the camera or double-click it to restore the default view. Include the task goal in your prompt. Press Esc or use the small icon next to the gripper controls to return without resetting the simulation.

用 MiniSkydive 测试时，推荐点击仿真台提示里的「进入简约模式」。也可以先关闭提示，选好任务和操控方式，再点右上角「简约模式」。简约模式只保留两路画面和当前展开的操控台。拖动主画面可以换视角，双击可恢复默认视角。请在指令里写清任务目标。按 Esc 或点夹爪区的收起图标可返回，场景不会重置。

### Single-arm prompt for MiniSkydive · 单臂测试指令模板

> Complete this task — [insert the goal]. Use the six end-effector controls and the gripper. Use only the two camera views and the on-screen controls. Check both views at the end. For a hold task, keep the gripper closed. Report what you see and any uncertainty. Do not reset, inspect the source or use an API.

> 请完成【填写任务目标】。使用六维末端增量和夹爪，只看两路相机画面，只用屏幕控件。完成后从两个视角检查结果；若要求悬停，保持夹爪闭合。说明你看到了什么、还有哪些不确定的地方。不要重置、查看源码或调用程序接口。

Grasping depends on contact and friction. The operator judges success from the images. For a screen-only trial, limit the agent to screen and input access. The source and developer tools can reveal the scene.

抓取由接触和摩擦决定，任务结果由观察者根据画面判断。做纯视觉测试时，应只给被测端屏幕与输入权限。源码和开发者工具可以查看场景信息。

## Feedback · 问题反馈

Select **问题反馈** on the simulator welcome page to open a GitHub issue. Include the scene, controls, steps and what happened. Leave out personal information.

在 `web/index.html` 的欢迎页点击「问题反馈」，登录 GitHub 后向本仓库提交问题。请写清任务场景、操控方式、操作步骤和实际结果，避免上传个人信息。

## Scope · 实验范围

This directory is based on upstream 619lyz/skydive-in-robotics `5ec0550`; see [`UPSTREAMS.md`](../UPSTREAMS.md) for the baseline and local additions. The original ten layouts remain inside the 50-task single-arm and 50-task dual-arm offline catalog. Two single-arm layouts follow the goals of [LIBERO-Spatial 03 and 06](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/libero/benchmark/libero_suite_task_map.py); their scenes, cameras, and initial states are custom. The other five original single-arm layouts are local exercises. In the dual-arm simulator, two original layouts adapt RoboTwin 2.0 and the local two-color sorting exercise is described in [the dual-arm guide](docs/dual.md). The remaining 43 single-arm and 47 dual-arm entries are parameterized tabletop layouts, not 90 independent task algorithms or generators. Editing an instruction changes only the goal text: it cannot create new objects, skills, collision bodies, or automatic success criteria for arbitrary goals.

本目录基于上游 619lyz/skydive-in-robotics `5ec0550`，基线与本地新增内容见 [`UPSTREAMS.md`](../UPSTREAMS.md)。原有 10 套布局保留在 50 项单臂与 50 项双臂离线目录中：两项单臂布局参考 LIBERO-Spatial 第 3、6 项目标并重建场景、相机与初始状态，另有五项原有单臂练习；双臂含两项参考 RoboTwin 2.0 的布局和一项原创双色分拣练习。新增 43 项单臂与 47 项双臂条目使用参数化桌面布局，不是 90 套相互独立的算法。改任务说明只替换目标文字，不会自动生成新物体、操作技能、碰撞体，也不会为任意语义目标生成成功判据。

The MCP and controlled-benchmark action tools send XYZ increments and gripper commands: single-arm increments use the base frame and dual-arm increments use a shared world frame. Other GUI benchmarks may also use buttons, numeric input, or drag/rotation controls. The robot is a simplified Franka Panda simulation with an 80 mm maximum gripper opening and approximate collision shapes. It is not a general real-robot controller; hardware limits, sensors, and safety checks from real hardware are not modeled.

MCP 与受控 Responses 基准的动作工具发送 XYZ 增量和夹爪命令，单臂采用基座系，双臂采用共享世界系；其他 GUI 基准还可使用按钮、数值输入或拖拽旋转控件。场景使用简化的 Franka Panda，夹爪最大开度 80 mm，碰撞采用近似几何；它不能当作通用真机控制。

## Models and contact geometry · 模型与碰撞边界

The new tabletop scenes use 28 converted food models from [Kenney Food Kit 2.0](https://kenney.nl/assets/food-kit), distributed under CC0; the bundled subset and conversion notes are in [`web/licenses/food.txt`](web/licenses/food.txt). The detailed Kenney meshes are visual. MuJoCo contact uses approximate shapes: flat bases with one or two simplified cylinders, boxes for elongated foods, and boxes, cylinders, segmented ring hulls or combined solids for tabletop props. The original ten scenes retain their earlier models and collision bodies.

新增桌面场景使用 28 种由 [Kenney Food Kit 2.0](https://kenney.nl/assets/food-kit) 转换的食物模型，采用 CC0 许可；打包子集与转换说明见 [`web/licenses/food.txt`](web/licenses/food.txt)。Kenney 精细网格只用于外观，MuJoCo 碰撞使用近似几何：食物以扁底配合一至两个简化圆柱或以盒体近似，桌面道具使用盒体、圆柱、分段环形凸体或组合体。原有 10 项场景保留先前模型与碰撞体。这些参数是仿真估算，食物外观网格并不能代表精确碰撞外形。

## Run locally · 本地运行

From a local checkout, open `skydive-in-robotics/web/index.html` in a browser with WebGL, WebAssembly and DecompressionStream support. Keep the `web/` folder intact. No build step is required.

下载并解压仓库，保留完整的 `web/` 目录，双击 `skydive-in-robotics/web/index.html` 即可离线使用。无需编译或安装 Python。

| Directory · 目录 | Contents · 内容 |
| --- | --- |
| [`web/`](web/) | Browser app, 50+50 scene catalog, source, food models, assets and dependencies · 网页、50+50 场景目录、源码、食物模型与依赖 |
| [`docs/`](docs/) | Task demos, controls, API and simulation limits · 任务演示、操作指南、接口与仿真边界 |
| [`bridge/`](bridge/) | Optional Python bridge for the single arm · 可选的单臂本机 Python 服务与示例 |
| [`tests/`](tests/) | Kinematics, contact physics and browser integration · 运动学、接触物理与网页联调测试 |

<details>
<summary>Developer commands · 开发与测试</summary>

Run from the `skydive-in-robotics/` directory. The browser console exposes `window.skydive`. The Python bridge controls the single-arm page in a local browser session.

在 `skydive-in-robotics/` 目录下执行命令。浏览器控制台可使用 `window.skydive`。Python 接口仅控制本地服务打开的单臂页面。

The headless tests require Node.js (tested with Node.js 24) and do not launch a browser. 无浏览器测试使用 Node.js（以 Node.js 24 验证）：

```sh
node tests/test_ik.cjs
node tests/tabletop.cjs
node tests/test_physics.cjs
node tests/dual_physics.cjs
node tests/dual_goals.cjs
```

The offline browser checks use desktop Chrome and separate Node and Python Playwright packages. Only the Node checks can use bundled Chromium: run `npx playwright install chromium` after npm installation and set `PLAYWRIGHT_CHANNEL=chromium` for each Node check.

离线浏览器回归默认使用桌面 Chrome。Node 版与 Python 版 Playwright 需分别安装。仅运行 Node 测试时，也可在 npm 安装后执行 `npx playwright install chromium`，再为各条 Node 测试命令设置 `PLAYWRIGHT_CHANNEL=chromium`。

```sh
# Node Playwright
npm install --prefix . --no-save --package-lock=false playwright@1.58.2
node tests/check_entry.cjs
node tests/check_dual.cjs
node tests/check_instruction.cjs

# Python Playwright
python3 -m venv ../.venv
../.venv/bin/python -m pip install -r ../performance/requirements.txt
../.venv/bin/python tests/check_camera_controls.py
../.venv/bin/python tests/check_tcp_controls.py
../.venv/bin/python tests/check_dual_numeric.py
```

The Python bridge controls only the single-arm page. Start it in one terminal, open [localhost](http://127.0.0.1:8765/#sim), and keep the page in the foreground. In a second terminal, the integration test walks every single-arm scene and resets the simulation while checking motion, observation and public fields.

Python 服务仅控制本地单臂页面。先在一个终端启动服务并打开 [localhost](http://127.0.0.1:8765/#sim)，保持页面在前台；另一个终端运行联调测试。`--all` 会依次检查 50 个单臂场景并重置模拟。

```sh
# Python 3.9+
python3 bridge/server.py
# second terminal
python3 tests/smoke_test.py --all
```

Build the standalone offline package from the repository root (Python 3 is sufficient); verification uses Playwright and Chrome from the root `.venv`:

从仓库根目录构建并验证独立离线包；构建只依赖 Python 3，验证使用根目录 `.venv` 中的 Playwright 和 Chrome：

```sh
.venv/bin/python skydive-in-robotics/packaging/package_sim.py --output /tmp/MiniSkydive-Simulator.zip
.venv/bin/python skydive-in-robotics/packaging/check_package.py /tmp/MiniSkydive-Simulator.zip
```

See the [standalone site build and deployment guide · 独立站点构建与部署](../README.md#独立站点部署). The generated ZIP and the synced GitHub Pages branch contain the launcher, upstream and project licenses, media attribution, all 100 tasks, the 28 food models and all runtime files from `web/`.

</details>

## License · 许可

Original upstream code and files derived from it remain under the [MIT License](LICENSE). Original code and documentation added by MiniSkydive Robotics Lab (xingkonglxl) are licensed under the root [Apache-2.0 License](../LICENSE). The 28 recordings and 28 poster images under `web/demos/` are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); attribution: MiniSkydive Robotics Lab (xingkonglxl), https://github.com/xingkonglxl/miniskydive-robotics. The RoboTwin task adaptations, MuJoCo, the Panda model, Three.js, the GitHub Octicon, the wood texture and the 28-model Kenney Food Kit subset retain their [upstream licenses and notices](web/licenses/); food conversion details are in [`food.txt`](web/licenses/food.txt).

上游原创代码及其派生文件沿用 MIT 许可证。MiniSkydive Robotics Lab (xingkonglxl) 新增的原创代码与文档采用根目录 [Apache-2.0 许可证](../LICENSE)。`web/demos/` 下的 28 条录像与 28 张封面采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，署名 MiniSkydive Robotics Lab (xingkonglxl)，来源 [MiniSkydive Robotics Lab](https://github.com/xingkonglxl/miniskydive-robotics)。[RoboTwin 任务移植](web/licenses/RoboTwin-LICENSE.txt)、物理引擎、机械臂模型、渲染库、GitHub 图标、木纹贴图及 Kenney Food Kit 2.0 食物模型子集遵循各自的许可条款，食物模型转换说明见 [`food.txt`](web/licenses/food.txt)。
