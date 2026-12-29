# DeepSeek 与 GPT-6.3 机械臂仿真实测 · 2026-12-29

[交互报告](index.html) · [实时操作回放](../../../skydive-in-robotics/web/demos/index.html?model=deepseek&all=1)

自部署 DeepSeek V4.1 Flash (1214) · OFF 的单次请求中位耗时为 0.362 秒，正式抬锅动作段为 5.09 秒；放碗和堆叠任务用尽 15 个动作批次。GPT-6.3 Astra · low 的单次请求中位耗时为 4.722 秒，42 次静态答题和 5 次正式闭环均通过。

下载并解压整个仓库，在浏览器中打开本目录的 `index.html`。报告与回放页通过相对路径连接，离线查看时保留原有目录结构。

| 实验 | 样本 | 结果与数据 |
| --- | --- | --- |
| 纯模型静态推理 | 14 题 × 3 轮 × 4 组 = 168 次 | [逐题、预热与长尾](benchmark-static.md) · [逐次 CSV](benchmark-static-results.csv) |
| 正式闭环仿真 | 5 种条件，共 19 次，每个条件和场景组合仅一次 | [完赛与物理核验](closed-loop-summary.md) · [CSV 中的 `formal` 行](closed-loop-results.csv) |
| 实时操作回放 | 8 条，单臂 5 条、双臂 3 条 | [动作段与片长](closed-loop-summary.md#实时操作回放) · 闭环 CSV 的 `supplementary` 行 |

## 部署与模型

Mac 桌面客户端经代理连接远端自部署服务，推理在远端执行。下表按请求配置分组，硬件型号、并发负载与实际权重均未核实。

| 部署 | 请求模型标识 | 静态推理 | 闭环仿真 |
| --- | --- | --- | --- |
| 自部署 DeepSeek V4.1 Flash (1214) | `deepseek-v4.1-flash-1214` | OFF、low | OFF、low、high |
| 原网关 DeepSeek V4 Flash | `deepseek-v4-flash` | low | low |
| GPT-6.3 Astra | `gpt-6.3-astra` | low | low |

两种 DeepSeek 部署对应不同的 checkpoint，服务未回显思考档位。GPT 请求 `priority`，实际回执为 `default`。

### 自部署 OFF 闭环与补录条件

- 本次基准 wrapper 为 `deepseek-v4.1-flash-1214` 设置 `thinking=false`、`enable_thinking=false`、`thinking_mode=chat`。OFF 不是通用客户端菜单选项。闭环单次输出预算为 6,144 个 token；静态测试为 4,096 个。
- 通过 Responses/MCP 控制 XYZ 增量和夹爪。完整界面（`full`），历史策略 `adaptive`，默认只发送当前图，可回看。单臂使用 `compact` 视图，双臂自动切换为 `raw`（1440 × 900）。补录在末次观察后按 4 秒保持要求复核。
- **补录分布。** OFF 共尝试 51 次，6 次连接错误；其余 45 次回执中，33 次达到动作批次上限（`max_batches`），3 次达到请求上限（`request_limit`），9 次收到最终回复（`final_message`）。其中 8 次经人工核验达成目标并收入回放，另 1 次误将番茄当作牛油果抓起。另有 3 次 low 补录均报错。

## 读数方法

- **静态耗时**从客户端发出请求到流式响应结束，含失败请求。11 道视觉题和 3 道无图题只判回答或工具参数，不执行动作。每组另有一次预热，正式首轮在预热后进行；第 2、3 轮合称热态，不能据此推断缓存命中。自部署 OFF、low、原网关 low、GPT low 分别通过 31、37、36、42 次，每组 42 次。
- **闭环动作段**从首帧到末次动作或观察；**端到端**还含启动、重置、最终回复或错误等待、复核及关页。以正式抬锅为例，自部署 OFF 端到端为 10.38 秒。原网关 low、GPT low 的协议完赛分别为 4/5、5/5；自部署 low 仅 1/5 完赛，但有 2/5 达成物理目标。自部署 high 仅试一次，超时未完成。
- **录像时长**包含动作段和后续复核。7 条动作段为 3.1–6.1 秒，橙色齿轮用时 20.9 秒，包含 3 次回看和多次修正。录像与封面的署名及许可见 [UPSTREAMS.md](../../../UPSTREAMS.md)。
