# MiniSkydive Robotics Lab · Dual-arm guide · 双臂仿真指南

[Try dual arms · 双臂在线仿真](https://xingkonglxl.github.io/miniskydive-robotics/web/dual/index.html) · [Home · 项目首页](https://github.com/xingkonglxl/miniskydive-robotics) · [Offline setup · 离线体验](../../README.md#立即体验) · [Local URLs · 本地入口](../../README.md#本地启动与直达入口) · [Guide · 操作指南](guide.zh-CN.md)

Choose **双臂仿真** on the simulator welcome page. For offline use, keep the `web/` directory intact and open `web/dual/index.html` locally. Two Franka Panda arms share a MuJoCo scene. The main view shows both arms, and each wrist camera shows one grasp.

在仿真器欢迎页选择「双臂仿真」。离线使用时，保留完整的 `web/` 目录，打开 `web/dual/index.html`。两台 Franka Panda 共用一个 MuJoCo 场景。用主视角观察双臂配合，用左右腕相机检查各自的抓取位置。

The dual-arm page groups 60 tasks by category, including 10 [asymmetric exercises](#非对称协作). Select a task in the menu, which uses the browser's native keyboard controls, or open a direct link with `?task=<ID>` such as `dual/index.html?task=breakfast`. The selected task's instruction and source category appear above the cameras.

页面按类别列出 60 项双臂任务，其中包括 10 项[非对称协作](#非对称协作)。可在任务下拉框中选择，使用浏览器原生键盘操作；也可用 `?task=<ID>` 直达，例如 `dual/index.html?task=breakfast`。当前任务说明和来源类别会显示在画面上方，切换任务会重置双臂与场景。

## First lift · 第一次抬锅

![拖动左、右两组控制轴可以分别操作两臂，右上角铅笔可改目标](dual-preview.png)

The default practice layout places each gripper above a handle. 初始练习布局中，两只夹爪分别位于两侧锅柄上方。

1. Switch to **按钮** (buttons), keep **世界系** (world), select **20 mm** and enable **双臂同步** (sync). 切换到「按钮」，保持「世界系」，选 **20 mm**，开启「双臂同步」。
2. On either panel, tap **Z−** six times, then **闭合** (close). 在任一侧点 **Z− 六次**，再点「闭合」。
3. Check both wrist views. With a handle between each pair of fingers, both openings should read about **36 mm**. Tap **Z+** six times and check that the pot clears the table and stays level. 从腕相机确认两侧都夹住锅柄，开度各约 **36 mm**。点 **Z+ 六次**，观察锅底是否离桌、锅身是否保持水平。

For **积木堆叠**, place the red block inside the four corner marks, stack the green block on top, then open both grippers. 做「积木堆叠」时，先把红色积木放在桌面四角标记内，再把绿色积木叠在上面，松开双爪。

In **双色分拣**, move the red and green blocks into their matching frames. 本仓库新增[双色分拣](dual-scenes.zh-CN.md)，用双臂把红色单点块和绿色双点块分别放入同色标记。

Other tasks include food preparation, desk arrangement, assembly, stacking, cooperative carrying, hand-offs and sorting. The selected goal appears above the cameras; the full ID, category and instruction are also searchable in the standalone launcher. 其余任务涵盖餐厨料理、桌面布置、装配维护、堆叠搭建、协同搬运、中央接力和双臂分拣等类别。选中任务后，画面上方显示任务目标；可在独立目录中按 ID、类别或目标搜索。

Use the pencil beside the goal or call `arms.setInstruction(text)` to change the instruction without moving either arm. Whitespace is collapsed to single spaces, and the single-line text is limited to 1–300 Unicode code points. Reset and shuffle keep the current goal; switching tasks loads the new task’s default goal.

点目标旁的铅笔或调用 `arms.setInstruction(text)`，可修改目标而不移动双臂。空白折叠为单个空格，单行文本限 1–300 个 Unicode 码点。重置和随机布局会保留当前目标，切换任务时恢复新任务的默认目标。

<a id="非对称协作"></a>

## Asymmetric cooperation · 非对称协作

Keep the arms independent for these tasks. For example, in `dual/index.html?task=fruit_dispatch`, the right arm leaves the apple on the low stand and moves clear before the left arm picks it up.

这组任务需要左右臂分工，建议关闭「双臂同步」。例如打开 `dual/index.html?task=fruit_dispatch`，先用右臂把苹果放到中央矮台，退开后再用左臂接手。

| 场景 | ID | 双臂分工 |
| --- | --- | --- |
| 腾台换展 | `stage_clear` | 左臂把高台上的蓝块放入木托盘并退开，右臂再把红块放上高台。 |
| 卸货装台 | `dock_shift` | 左臂把矮台上的黄块放入绿框，右臂把红块搬上高台。 |
| 果盘接力 | `fruit_dispatch` | 右臂把木板上的苹果放到矮台并退开，左臂再把苹果放到白盘中央。 |
| 书台归车 | `book_return` | 左臂把蓝书上的黄块放入蓝筐并退开，右臂再把玩具车放到书上。 |
| 工件换座 | `sample_swap` | 右臂把高台上的电芯直立放入木托盘，左臂把白盘里的蓝块移上高台。 |
| 悬盖装箱 | `lid_assist` | 左臂揭盖并悬停在琥珀框上方，右臂把红块放入绿箱并退开，左臂再盖好箱盖。 |
| 分层配餐 | `snack_relay` | 左臂把木板上的麦芬放入白盘并退开，右臂再把奶盒直立放到蓝垫上。 |
| 拆塔补位 | `rack_rebuild` | 右臂把顶层黄块移上矮台并退开，左臂再把下层蓝块叠到红块上。 |
| 取轴验件 | `spool_gauge` | 左臂从木柱取下红线轴，放到蓝框并退开，右臂再把线轴套到蓝柱底座。 |
| 换筐补货 | `crate_reload` | 右臂把蓝筐里的奶盒立到木板上并退开，左臂再把矮台上的苹果放入空筐。 |

## XYZ input · 数值增量

Use either arm’s XYZ field to enter three signed deltas in millimetres, separated by spaces or commas. Enter or **应用** submits one translation in the selected frame. The world readout shows measured position, even when the tool frame is selected. Invalid input stays selected for correction.

在本仓库的双臂页面中，每侧都能输入 XYZ 增量，例如 `10 -5 0`。按回车或点「应用」一次平移三个轴，单位为毫米，不乘上方的按键步长。单次向量长度上限 300 mm；数字格式、限位或逆运动学校验失败时，两臂都不发令。输入框旁始终显示实测世界坐标。切换坐标系、同步、任务或重置布局时会清空未提交的输入。

在默认抬锅布局中，选世界系、开启「双臂同步」，在任一侧输入 `0 0 -120` 后回车。观察双腕相机，两侧对准锅柄后点一次「闭合」。确认两个夹爪都夹住锅柄，再输入 `0 0 120` 后回车。两侧的提交按钮此时都标为「双臂」，只需提交一次。按 Esc 恢复独立控制。

## Controls · 操控

Each end effector (EEF) is a parallel gripper. Its tool center point (TCP) lies between the fingers. 每条臂的末端执行器（EEF）是平行夹爪，工具中心点（TCP）位于两指之间。

The page opens in **拖拽** (drag) mode. Each arm has an arrow pad for X/Y/Z translation and a ring pad for roll/pitch/yaw rotation. Drag an arrow in its labelled direction to move the TCP, or drag around a coloured ring to rotate it. Standard translation scales pointer travel to about 2 mm per CSS pixel, and rotation preserves the angular travel around the ring; select **精细** or hold Shift for 20% sensitivity. **按钮** switches back to the original step grid. The selected world/tool frame applies to the gesture, and camera drags never move either arm.

页面默认进入「拖拽」模式。每条臂都有用于 X/Y/Z 平移的箭头盘和用于横滚/俯仰/偏航的旋转圆环；沿箭头方向拖动可平移 TCP，沿对应颜色的圆环拖动可旋转。标准平移约为每 CSS 像素 2 mm，旋转按圆环上的实际转角同步到夹爪；选择「精细」或按住 Shift 可降到 20%。点「按钮」切回原有步进按钮。一次拖动沿用开始时的世界系或工具系，拖动主视角不会带动机械臂。

Dragging on either arm sends only that arm unless **双臂同步** is enabled. The same drag, keyboard or gripper control is then applied to both arms. Escape, a cancelled pointer, focus loss or a page resize aborts an in-progress drag before its next queued update. Starting a drag also clears unsubmitted XYZ input so stale typed values cannot fire later.

默认只控制正在拖动的这一侧；开启「双臂同步」后，同一拖动、按键或夹爪操作会同时发给两臂。按 Esc、指针被取消、窗口失焦或尺寸变化时，拖动会在下一次排队更新前中止；开始拖动也会清空尚未提交的 XYZ 输入，避免旧输入随后误触发。

| Control · 控件 | English | 中文 |
| --- | --- | --- |
| 拖拽 · 按钮 · Drag / Buttons | Drag performs continuous relative motion; Buttons uses fixed XYZ and rotation steps. Both keep the selected frame and button step values. | 拖拽用于连续相对运动，按钮用于固定 XYZ 与旋转步长；两种方式共享坐标系，并保留按钮步长设置。 |
| 标准 · 精细 · Standard / Fine | Standard maps pointer travel to about 2 mm per CSS pixel and ring travel to the same angle on the gripper. Fine is 20%; holding Shift temporarily applies the same reduction. | 标准平移约每 CSS 像素 2 mm，圆环按实际转角同步到夹爪；精细为 20%，按住 Shift 可临时进入精细灵敏度。 |
| L / R · 双臂同步 | The arms start independent. Sync sends the same increment or gripper command to both. Press Esc to unlink. | 默认独立控制。同步后，任一侧的增量和夹爪指令都会发给双臂。按 Esc 取消同步。 |
| X, Y, Z · Rx, Ry, Rz | Translate the TCP or rotate about it. Steps start at 5 mm and 1°. Pick a preset or type a value and press Enter. Hold ± to repeat. Touchscreens support multiple buttons at once. | 平移 TCP 或绕 TCP 旋转。默认步长为 5 mm 和 1°。点选步长，或输入数值后按回车。长按 ± 连续操作，触屏支持同时按多个按钮。 |
| 世界系 · World | Both arms share fixed axes. In the initial view, +X points right, +Y away from you and +Z up. | 两臂共用固定坐标轴。初始视角下，+X 向右，+Y 朝画面深处，+Z 向上。 |
| 工具系 · Tool | Each gripper follows its own axes. At startup, the two tool +X axes point in opposite directions. | 各臂沿自身夹爪坐标轴运动。初始姿态下，两臂工具系的 +X 方向相反。 |
| 闭合 / 张开 · Gripper | Close, open or adjust the gap by 1 mm with ±. The readout shows the measured gap. | 点击闭合、张开，或用 ± 每次微调 1 mm。数字显示实测开度。 |
| 主视角 · Camera | Drag to orbit, Shift-drag to pan, scroll to zoom and double-click to reset the camera. The control axes stay fixed relative to the selected frame. | 拖动旋转视角，按住 Shift 拖动平移，滚轮缩放，双击复位。切换视角不改变控制坐标系。 |

## Browser API · 网页接口

Run this in the dual-arm page console after loading the initial layout. Both grippers move up 5 mm while the right one closes by 10 mm. 在双臂页面初始布局加载完成后，在浏览器控制台运行以下示例。两个夹爪同时上移 5 mm，右夹爪同时合拢 10 mm。

```js
const arms = window.skydive;
const state = arms.step({
  left:  { ee: [0, 0, 5, 0, 0, 0] },
  right: { ee: [0, 0, 5, 0, 0, 0], frame: 'world', gripper: -10 },
});
console.log(state.left.tcp.positionMm, state.right.gripperMm);
const { main, leftWrist, rightWrist } = arms.observe();
```

`step()` validates all requested arms before moving either and returns measured feedback. An omitted arm keeps its target. On-screen sync and step sizes apply only to the controls.

`step()` 先校验所有指定手臂的动作，再一起发令并返回实测反馈。未指定的手臂维持原目标。界面上的同步开关和步长只影响屏幕控件。

| Field · 字段 | English | 中文 |
| --- | --- | --- |
| `ee` | `[dx, dy, dz, rx, ry, rz]` gives a translation in mm and a rotation vector in degrees. Maximum vector lengths are 300 mm and 90° per step. | 前三项为平移量（mm），后三项为旋转向量（度）。每步两个向量的长度上限分别为 300 mm 和 90°。 |
| `frame` | `world` by default, or `tool` using the gripper axes at the start of the step. | 默认 `world`。选 `tool` 时采用动作开始时的夹爪坐标轴。 |
| `gripper` | Add mm to the measured gap. Positive opens, negative closes. Target range is 0–80 mm. Zero or omission keeps the previous command. | 相对实测开度的毫米增量，正开负合，目标范围 0–80 mm。填 0 或省略会保留原指令。 |

`getState()` returns `sceneId`, `instruction`, `revision`, `left` and `right`. Each arm reports `jointsDeg`, `gripperMm`, `tcp.positionMm` relative to the center of the tabletop and `tcp.quaternion` in XYZW order. `observe()` adds three PNG data URLs to the state. Use `capture('leftWrist')` for one view.

`getState()` 返回任务标识、任务说明、指令编号和左右臂反馈。各臂反馈包括关节角、实测开度、以桌面中心为原点的 TCP 世界坐标和 XYZW 顺序的四元数。`observe()` 返回 `state` 和三路 PNG 数据网址。可用 `capture('main')`、`capture('leftWrist')` 或 `capture('rightWrist')` 单独取图。

## Repeat a layout · 复现布局

The crossed arrows shuffle the layout. The circular arrow restores the current layout. To repeat a setup across sessions, choose a scene ID and seed in advance. Call `arms.selectScene('stack_blocks_two', 42)` with your chosen values. Seed 0 selects the practice layout. Seeds 1–4294967295 generate layouts in this simulator. Use `arms.listScenes()` for task IDs, `arms.reset()` to restart and `arms.resetView()` to reset only the camera.

交叉箭头随机换布局，回转箭头重置当前布局。跨会话复现实验时，先指定任务标识和种子，用 `arms.selectScene('stack_blocks_two', 42)` 这样的调用载入。种子 0 对应练习布局，1–4294967295 生成本项目的随机布局。用 `arms.listScenes()` 查看任务标识，`arms.reset()` 重置场景，`arms.resetView()` 仅复位镜头。

For the 57 data-driven tabletop tasks, a nonzero seed translates every prop and target mark together in X/Y by at most ±8 mm, preserving their relative layout; the two RoboTwin adaptations retain their independent sampling.

在 57 项数据驱动桌面任务中，非零种子会把所有物件与标记一起在 X/Y 各平移最多 ±8 mm，保持相对布局不变；两项从 RoboTwin 移植的任务继续使用各自的独立采样。

## Scope and credits · 仿真范围与来源

Each arm uses inverse kinematics. Contact and friction determine the grasp. Check the images for slipping or collisions. The API omits object poses, contact flags and task scores. For screen-only trials, give the agent access only to the screen and input devices.

两臂分别求解逆运动学，抓取取决于接触和摩擦。请从画面检查滑动和碰撞。接口不提供物体位姿、接触标志或任务分数。做纯视觉测试时，只向智能体开放屏幕与输入权限。

The two dual-arm tasks from `619lyz/skydive-in-robotics`, `lift_pot` and `stack_blocks_two`, adapt RoboTwin 2.0 [Lift Pot](https://robotwin-platform.github.io/doc/tasks/lift_pot.html) and [Stack Blocks Two](https://robotwin-platform.github.io/doc/tasks/stack_blocks_two.html) using the [upstream layout rules](https://github.com/RoboTwin-Platform/RoboTwin/tree/11702113eb0ef07d57222e2de88770d020b925c5/envs) under the [MIT license](../web/licenses/RoboTwin-LICENSE.txt). This browser simulation uses its own geometry, camera poses, base placement, physics and random sequence. The pot and lid form one rigid body. Results apply to this simulator only.

上游 `619lyz/skydive-in-robotics` 的两项双臂任务（`lift_pot`、`stack_blocks_two`）参考 RoboTwin 2.0 的抬锅、积木堆叠及布局采样规则，沿用上游 MIT 许可。网页版使用自建几何体、相机与基座布局、物理参数和随机序列。锅盖与锅身为同一刚体。实验结果仅适用于本仿真环境。

This repository adds two-color sorting (`sort_blocks_two`) and 57 parameterized tabletop tasks. The tabletop tasks use 20 of the 28 converted [Kenney Food Kit 2.0](https://kenney.nl/assets/food-kit) models under CC0; see [`food.txt`](../web/licenses/food.txt). Detailed food meshes are visual only. Contact uses simplified flat bases, cylinders, boxes and combined tabletop shapes defined in `web/src/tabletop.js`, so object silhouettes should not be read as exact collision geometry.

本仓库新增双色分拣（`sort_blocks_two`）和 57 项参数化桌面练习。双臂场景使用共享模型库中 28 种 [Kenney Food Kit 2.0](https://kenney.nl/assets/food-kit) CC0 食物模型中的 20 种，来源与转换说明见 [`food.txt`](../web/licenses/food.txt)。精细食物网格只用于渲染；接触碰撞采用 `web/src/tabletop.js` 定义的扁底、简化圆柱、盒体和组合体，画面轮廓不等于精确碰撞几何。
