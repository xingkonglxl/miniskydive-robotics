# 闭环仿真：正式试验与实时操作回放

## 正式试验

[逐次统计 CSV](closed-loop-results.csv) 中仅 `sample_type=formal` 的 19 行参与下表。每个条件和场景只试一次；三组 low 覆盖相同 5 个场景，OFF、high 仅覆盖其中 3 个和 1 个。表中耗时中位数只取协议完赛样本。

| 条件 | 协议完赛 | 物理通过 | 完赛首末帧中位数（秒） | 完赛端到端中位数（秒） |
| --- | ---: | ---: | ---: | ---: |
| GPT low | 5/5 | 5/5 | 25.23 | 30.63 |
| 原网关 low | 4/5 | 4/5 | 34.85 | 40.31 |
| 自部署 low | 1/5 | 2/5 | 28.62 | 34.28 |
| 自部署 OFF | 1/3 | 1/3 | 5.09 | 10.38 |
| 自部署 high | 0/1 | 0/1 | — | — |

[闭环基准](../../responses_loop_bench.py) 通过 Responses 和 MCP 驱动浏览器仿真，使用受控 XYZ 增量与夹爪操作。历史策略 `adaptive`，界面 `full`，单臂视图 `compact`、双臂自动转 `raw`。静态测试结束后，三路服务并行运行，自部署各试验串行。每次最多 15 个动作批次；在请求前检查首帧起算的 180 秒上限，正在等待的请求可能使实际耗时超过上限。部署、模型和回执差异见[实验说明](README.md#部署与模型)。

- **协议完赛**：收到最终回复，未因异常或上限退出。**物理通过**：根据核验帧、终态和动作日志人工判定仿真目标达成，没有自动判定器。未完成单列，不算通过。
- **首末帧**：首帧至最后一次动作或观察。只有初始帧时为 0；即使没有动作，观察也可能使其大于 0。**wall**：从启动到开始最终核验，含重置、界面准备、模型请求和工具调用。**端到端**：从启动到核验及关页结束。**模型 API**：各次模型请求耗时之和，含传输。
- 下表时间单位均为秒，保留源记录的毫秒精度。“请求/批/回看”分列模型请求、动作批和历史回看次数。

| 条件 | 场景 | 协议 | 物理 | 首末帧 | wall | 端到端 | 模型 API | 请求/批/回看 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| GPT low | `spatial03` | 完赛 | 通过 | 22.054 | 29.378 | 29.573 | 25.027 | 5/4/0 |
| GPT low | `lift_pot` | 完赛 | 通过 | 25.983 | 32.602 | 32.801 | 29.454 | 5/4/0 |
| GPT low | `stack_blocks_two` | 完赛 | 通过 | 43.457 | 48.511 | 48.644 | 43.283 | 8/7/0 |
| GPT low | `balanced_tray` | 完赛 | 通过 | 25.234 | 30.151 | 30.630 | 27.117 | 5/3/0 |
| GPT low | `lemon_hold` | 完赛 | 通过 | 15.114 | 20.447 | 20.841 | 17.795 | 4/2/0 |
| 原网关 low | `spatial03` | 完赛 | 通过 | 97.560 | 104.552 | 104.737 | 89.684 | 14/12/5 |
| 原网关 low | `lift_pot` | 完赛 | 通过 | 31.949 | 36.374 | 37.500 | 32.347 | 8/7/1 |
| 原网关 low | `stack_blocks_two` | 流式失败 | 失败 | 61.877 | 93.462 | 93.661 | 89.341 | 8/7/1 |
| 原网关 low | `balanced_tray` | 完赛 | 通过 | 37.745 | 42.313 | 43.113 | 37.306 | 9/8/1 |
| 原网关 low | `lemon_hold` | 完赛 | 通过 | 31.252 | 36.182 | 37.311 | 30.906 | 9/7/0 |
| 自部署 low | `spatial03` | 截断 | 通过 | 97.761 | 133.615 | 133.807 | 127.207 | 10/7/1 |
| 自部署 low | `lift_pot` | 截断 | 失败 | 0.000 | 37.957 | 38.102 | 36.364 | 1/0/0 |
| 自部署 low | `stack_blocks_two` | 截断 | 失败 | 51.740 | 86.049 | 86.185 | 84.027 | 3/2/0 |
| 自部署 low | `balanced_tray` | 截断 | 失败 | 6.003 | 42.141 | 42.318 | 40.937 | 2/0/0 |
| 自部署 low | `lemon_hold` | 完赛 | 通过 | 28.620 | 31.667 | 34.281 | 28.767 | 11/3/0 |
| 自部署 OFF | `spatial03` | 批次用尽 | 失败 | 62.720 | 66.328 | 68.471 | 57.655 | 15/15/6 |
| 自部署 OFF | `lift_pot` | 完赛 | 通过 | 5.087 | 6.794 | 10.383 | 4.113 | 6/5/0 |
| 自部署 OFF | `stack_blocks_two` | 批次用尽 | 失败 | 17.151 | 19.285 | 21.454 | 12.103 | 15/15/0 |
| 自部署 high | `spatial03` | 超时 | 未完成 | 163.506 | 195.815 | 195.992 | 191.895 | 9/6/1 |

### 速度和失败原因

- 同为双臂抬锅，自部署 OFF 的首末帧为 5.087 秒，端到端 10.383 秒。模型请求 6 次合计 4.113 秒，工具合计 2.660 秒，核验前还需等 3.456 秒。其余两个 OFF 场景均用尽 15 批。
- 自部署 low 的 4 次截断均耗尽单次 6,144 个输出 token（含思考）的预算。`spatial03` 在第 7 批已把碗放在盘上，但第 10 次模型请求截断；这是物理通过而协议未完赛的唯一例子。high 在同一场景耗时 195.992 秒，超时时仍未松爪。
- 原网关 low 的堆叠任务在第 8 次请求收到 `response.failed`。原网关抬锅和抬托盘按已抬升 80 mm 并保持判为通过，未另设更高的离桌阈值。

## 实时操作回放

[自部署 DeepSeek V4.1 Flash (1214) · OFF](../../../skydive-in-robotics/web/demos/index.html?model=deepseek&all=1) 的 8 条录像以 ×1 原速呈现完整操作，保留模型等待和 4 秒保持复核。7 条动作段为 3.1–6.1 秒，橙色齿轮经历 3 次回看和多次修正，用时 20.9 秒。[实验说明](README.md#自部署-off-闭环与补录条件)列出补录设置与全部尝试分布。

| 场景 | 目标 | 动作段（秒） | 片长（秒） | 回放 |
| --- | --- | ---: | ---: | --- |
| `apple_dish` · 1 | 单臂夹住红苹果并水平抬离桌面（自定义） | 3.6 | 7.84 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-apple_dish-1) |
| `apple_dish` · 2 | 单臂夹住红苹果并水平抬离桌面（自定义） | 4.4 | 8.64 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-apple_dish-2) |
| `lemon_hold` · 1 | 单臂夹住柠檬并水平抬离桌面（自定义） | 3.1 | 7.32 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-lemon_hold-1) |
| `lift_pot` · 1 | 双臂各夹一侧锅柄，水平抬锅离桌（目录目标） | 6.1 | 10.40 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-lift_pot-1) |
| `lift_pot` · 2 | 双臂各夹一侧锅柄，水平抬锅离桌（目录目标） | 5.3 | 9.52 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-lift_pot-2) |
| `egg_cradle` · 1 | 单臂夹住鸡蛋并水平抬离桌面（自定义） | 4.2 | 8.44 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-egg_cradle-1) |
| `gear_fit` · 1 | 单臂夹住橙色齿轮并水平抬离桌面（自定义） | 20.9 | 25.12 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-gear_fit-1) |
| `balanced_tray` · 1 | 双臂抬托盘：各夹一侧托盘手柄，水平抬离桌面（自定义） | 5.8 | 10.04 | [原速播放](../../../skydive-in-robotics/web/demos/index.html?clip=deepseek-local-off-balanced_tray-1) |

## 复算与数据来源

正式数据取自逐次试验汇总。`supplementary` 只收录以上 8 条：协议、请求数、批次、回看、思考 token 和各阶段耗时来自对应补录试验的 `summary.json`，物理结果来自人工核验，片长 `video_s` 取自 MP4 容器。试验计时从毫秒换算为秒，CSV 保留三位小数，录像及上表的动作段显示到一位小数。空白表示不适用或未收录，不补零。

按 `sample_type=formal` 过滤，再按 `condition` 分组，以组内行数为分母，分别累加 `protocol_completed` 和统计 `physical_status=success`。只在正式组 `protocol_completed=1` 的行上对 `first_frame_to_last_frame_s`、`end_wall_s` 取中位数。偶数取中间两项均值，表中中位数保留两位小数。

CSV 中 `tool_calls_total_s` 已含稳定等待和截图，不重复相加。`verification_wait_s` 是核验前额外等待时间。正式试验的 `thinking_tokens` 在自部署组取代理记录的全部请求（含截断），其他组取试验汇总；记录为 0 不代表底层一定没有推理。`clip` 是[实时操作回放](../../../skydive-in-robotics/web/demos/index.html)的文件名主体。
