# MiniSkydive Robotics Lab · Changelog · 更新日志

[Home · 项目首页](https://github.com/xingkonglxl/miniskydive-robotics) · [Guide · 操作指南](docs/guide.zh-CN.md) · [Feedback · 问题反馈](https://github.com/xingkonglxl/miniskydive-robotics/issues/new) · [Replays · 实时回放](../README.md#实时操作回放)

## 2026-12-29 · MiniSkydive Robotics Lab

This repository adds 10 [asymmetric cooperation tasks](docs/dual.md#非对称协作), bringing the catalog to 50 single-arm and 60 dual-arm tasks. The title of `spatial06` is now **黑碗放上白盘**. Its goal is unchanged: move the black bowl from the white ramekin to the white plate.

本仓库新增 10 项[非对称协作](docs/dual.md#非对称协作)任务，目录现有 50 项单臂和 60 项双臂任务，共 110 项。`spatial06` 的展示标题改为「黑碗放上白盘」，目标仍是从白色烤盅上取下黑碗，放到白盘上。

The simulator welcome page now offers a guide, feedback and replays. The [offline package](../README.md#立即体验) includes real-time recordings, filterable by model and arm type. The replay opens on complex multi-stage tasks and plays muted automatically; simpler historical samples remain behind direct links.

仿真器欢迎页顶部提供「操作指南」「问题反馈」「实时回放」。[离线包](../README.md#立即体验)收录原速录像，可按模型和臂型筛选。回放页优先展示复杂多阶段任务并自动静音播放；历史简版样本保留报告直达入口。

Six single-arm and six dual-arm tasks now require a sequence of moves. Try opening and closing the toy bin (`toy_bin`) or passing blocks through a shared dish to build two stacks (`color_match`).

单臂和双臂各有 6 项任务升级为连续操作。单臂「玩具归箱」要先移开箱盖，放入玩具车后再盖好；双臂「颜色配对」要拆开两摞积木，经中央白盘交接，再按颜色重新堆叠。

## Upstream history · 上游历史

The following entries come from 619lyz/skydive-in-robotics. 以下记录来自上游 619lyz/skydive-in-robotics，导航已更新为本仓入口。来源见 [UPSTREAMS.md](../UPSTREAMS.md)。

Copyright (c) 2026 619lyz · [MIT License](LICENSE)

### 2026-12-16 · Dual-arm simulation · 双臂仿真

- **Two new tasks.** Lift a pot by its handles or stack the green block on the red one. Both tasks start with a practice layout. Shuffle to try another layout or reset to repeat the current one.
- **Three camera views.** Drag the main view to change the angle. Use the two wrist cameras to check each grasp.
- **Independent or synchronized control.** Move and rotate each gripper in six dimensions. Enable sync to send the same command to both arms. Press Esc to unlink them. The JavaScript API can also move the two arms in different directions in one step.
- **Home page.** Choose either simulator from the two blue buttons. The existing single-arm and focus-mode links still work.

- **新增两项任务**　双臂夹住两侧锅柄抬锅，或把绿色积木叠在红色积木上。首次进入使用练习布局，支持随机换布局和重置当前布局。
- **三路相机**　拖动主视角观察双臂配合，通过左右腕相机分别检查抓取位置。
- **独立与同步控制**　每只夹爪都能独立平移、旋转和开合。开启「双臂同步」后，操作任一侧就能同时控制两臂，按 Esc 取消同步。JavaScript 接口支持在同一步给两臂发送不同动作。
- **首页入口**　用两个蓝色按钮选择「单臂仿真」或「双臂仿真」。原有的单臂和简约模式直达链接继续可用。

These browser tasks adapt RoboTwin 2.0 layouts for MuJoCo. 两个任务参考 RoboTwin 2.0 的布局，在浏览器里用 MuJoCo 运行，结果仅适用于本项目。

[Dual-arm guide: pot lifting, block stacking and API · 双臂抬锅、积木堆叠与接口](docs/dual.md)

### 2026-12-15 · Single-arm simulation · 单臂仿真

- Five Franka Panda tasks with a main camera and a wrist camera. Choose joint controls, end-effector increments or the drag controls. Focus mode keeps the camera views and selected controls on screen.
- 首次发布五项 Franka Panda 单臂任务。通过主视角和腕部相机观察，可选关节角、末端增量或拖拽控制。简约模式只保留两路画面与选中的控件。

[Single-arm guide · 单臂操作与接口](docs/guide.zh-CN.md#单臂仿真) · [Focus mode · 简约模式](docs/guide.zh-CN.md#简约模式)
