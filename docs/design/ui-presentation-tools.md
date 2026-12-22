# UI 呈现工具

**Status:** Implemented — 确定性链路已验证，模型选择质量和真实 WebView 待验收

**Updated:** 2026-10-07

本文维护当前呈现能力和接入边界。[ADR](../architecture/decisions/2026-10-04-reference-based-presentation-tools.md)
记录取舍，设计与实施记录（未随本版提供）
记录分阶段过程。领域契约仍为 Plant 9.0.0；独立[呈现契约 1.1.0](../../shared/home-energy/assets/presentation-schemas.json)
拥有输入、组件和事件字段，本文不复制完整 schema。

## 能力和责任

| 模型工具 | 输入 | 展示内容 | 原结果要求 |
|---|---|---|---|
| `present_energy_trend` | `result_ref`、有序唯一 `series[].metric`（1–3 项） | 时点折线、时间桶柱形、两区间分组柱形或价格阶梯 | Timeseries DETAIL 有有效点；Statistics TIME/TREND 有兼容累计桶；PRICE_SERIES 选择 importPrice |
| `present_energy_composition` | `result_ref` | 区间总量和环图，或分时组成堆叠柱形 | Statistics PERIOD 组成 READY，或 TIME_BUCKETS 至少一个桶 READY |

LIVE_MCP 注册两项本地呈现工具，实际描述和参数从呈现契约派生。无模型自填数值、时间点、布局或长解释。
SUMMARY、仅统计总值/汇总比较、诊断不产生呈现引用；普通回答负责关键数值、比较、诊断和建议。
Agent 按问题判断是否需要可视化；文字给出结论，组件承载细节。简单问题可只用文字，答案充分后停止。
不新增 UI Skill、指标卡片工具或诊断展示工具。

服务端仅将模型已获得的领域结果映射为组件；不补查隐藏全源点、不平滑/重采样、不重算累计量或归属路径。
趋势不得跨结果叠加、混合单位或静默过滤选择。同一统计结果的 TIME/TREND 对比按平台 PERIOD_OFFSET pairs 映射分组柱图，保留两组日期；TIME_BUCKETS 组成映射堆叠柱图；PRICE_SERIES 以 importPrice 选择映射原生 15 分钟阶梯图，保留币种、负值、发布信息和空缺。组成保留全部路径及平台顺序、数量与占比，包括每个时间桶的独立可用状态。

## 从取数到历史恢复

```text
Plant MCP -> Adapter 校验原结果（9.0.0）
                   |
                   v
       Store: presentation-results 固定领域快照
                   |
         data + presentation{result_ref, available, evidence_path}
                   |
                   v
       LLM: 原生呈现调用（引用 + 必要指标选择）
                   |
                   v
   Middleware 保存 answer manifest 与稳定文字/组件位置
                   |
                   v
   执行器验证选择 -> 映射同一快照 -> 保存 component
                   |                         |
                   |                         v
                   |               SDK custom READY -> 前端 reducer
                   v                         |
       短工具结果：READY + component_id      有序文字 + 两种组件

重新打开聊天：
  GET state -> 消息 + answer_manifest
       |
       v
  GET presentations?answer_id=... -> 当时的组件快照
       |
       v
  同一个 reducer -> 原顺序恢复；不调用 LLM、Plant 或展示工具
```

结果的 `available` 来自实际内容；它不重复领域数值。仅成功保存后提供 `result_ref`。
保存失败保留原 data 并返回简短文字回退说明，不产生悬空引用。
`/artifacts/presentation_results/<ref>.json` 是同一原结果的只读 JSON 视图，不复制 Store 元数据。
文件列表、搜索、分页读取沿用现有 Backend 协议。模型没有写入权限。
现有 FilesystemMiddleware 的派生实现仅在卸载后保留引用说明，不建立第二套卸载机制。

## 顺序、存储和版本

三类 Store namespace 均附可信 user_id / plant_id / conversation_id：

- `presentation-results`：领域快照、原生调用 ID、领域版本与内容哈希；
- `presentation-components`：展示快照、原引用/选择、组件版本与哈希；
- `presentation-answers`：用户消息锚点、回答状态、有序块和 revision；文字引用原生 AI 消息 ID。

稳定 ID 由原生消息/调用标识生成。一次调用内部重放复用组件标识；新的呈现调用产生新组件。
首次呈现调用开启可见回答边界；同一 AI 消息的可见文字排在其工具数组前，其后按原生消息顺序追加。
取数过程仍为开发时间线，不把隐藏 think 或此前取数说明提升为答案。
位置先确定，再并行补齐；同类组件不相互覆盖。客户端忽略旧/重复 revision。

先保存 manifest 关联，再保存完整 READY 组件，最后发送事件。两个 Store 写入没有隐含事务。
孤立组件不通过历史接口展示；同一执行可以按原键补齐，不同内容冲突不覆盖旧事实。
正常结束标为 COMPLETE；停止为 STOPPED；运行失败为 FAILED。未完成组件取消，已完成组件保留。
终止状态保存后再结束正常/错误流；断线取消也执行持久清理。清理失败有服务端日志，删除中会话允许重试清理。

服务端沿用 `messages`、`values` 并增加经 schema 校验的 `custom`，不更换 SDK 或手写 SSE parser。
`answer_manifest` 轻量事件提供位置，`presentation` 事件提供完整组件；组件数据不进入模型短工具结果或 values。
模型整轮结束后才登记持久文字块。生成期间，前端在服务端已确认的回答边界内，按原生消息顺序临时插入
尚未登记的可见 token 文字；不等待下一次 manifest，不提升边界之前的过程文字或 think，不跨用户 turn。
后续 manifest 替换临时位置，不重复文字、不回写临时 ID。组件在完整 READY 到达时显示，不逐字段拼装。
GET state / presentations 使用已有会话所有权检查；跨会话引用不可用，不透露另一会话结果是否存在。
删除会话同时清理三个 namespace 与原文件记录。前端只支持组件/事件版本 1；未知历史版本显示简短不可展示提示，不重新生成事实。

## 图形、复制与反馈

前端使用通过官方 CLI 引入的 shadcn/ui Chart、Card 和 Skeleton，图形及交互由 Recharts 3.8.0 提供。
白色卡片、轻量网格、紧凑提示层和暖金/蓝/深青绿系列色与 WattWeave App 参考图对齐。图表组件按需加载，
纯文字聊天不加载图表库；组件按快照记忆化，流式文字更新不重新映射图表数据。
前端在 manifest/PENDING 到达后立即显示独立于图表库的轻量卡片骨架及“正在准备图表”，并行预加载图表模块。READY 后模块仍未就绪超过 300ms 时显示“正在绘制图表”；快速加载不强制停留。该提示覆盖模块等待及首次布局：SVG 具有有效尺寸后经过两个 requestAnimationFrame 回调再移除骨架；这是本地首次绘制机会检测，不是服务端 READY 的语义。FAILED、CANCELED 与模块加载/渲染失败在原块位置保留简短提示，不暴露内部错误。所有局部状态均不阻塞 Agent 或后续文字流。

- SOC 轴固定 0–100%；功率轴包含零并保留购/售电、充/放电符号。相同单位系列共享坐标，图例顺序固定。
- 原 null 与已知 missingPeriods 断开连线；相邻有效点间隔等于原采样间隔时可连线，因为中间不存在预期采样点；这也兼容旧覆盖摘要误报缺失。其余跨度必须有完整覆盖证据且不跨缺口；缺口列表不完整时不连接非相邻原始采样点。一个有效点显示单点提示；独立点显式使用系列填充色，避免白色背景下不可见。
- TIME 柱按原 start,end) 的时间戳中点定位，横轴为连续时间并显示区间边界；日区间结束于当地午夜时标为 24:00。柱对应原 [start,end)，null 显示缺失而非零；精确时间保留时区偏移和实际首尾桶边界。
- 标题、坐标与提示层按 `period.timezone` 格式化当地时间，不截取 ISO 字符串假定时区；坐标计算保留原时间戳。
- 图表支持触屏点选和键盘选择；精确区间与数值按需显示在提示层。默认只呈现标题、时间范围、单位、坐标和必要图例，不提供“查看数据”入口或重复操作说明；正常完整覆盖不额外说明。
- 环图中心始终显示总量；不使用遮挡中心的浮层，点选环段或来源列表高亮对应行。列表按来源/去向、电量、占比三列对齐，手机仍保持同行。家庭负载来源显示“光伏供电 / 电网购电 / 电池放电”；共同去向的组成按来源显示，共同来源的组成按去向显示，原路径保留在快照和复制数据中。
- 光伏统一暖金色（太阳），电网及负载蓝色，电池深青绿色，同一标识在图表与图例中一致。
- 组成保留零项；总量零不画比例环，占比为“—”。环图读取平台占比，不重算数量或调整原占比使其强行相加为 100%。
- 主要读数舍入：功率最多 3 位小数，其余最多 2 位；低于可见精度的非零数以阈值表示，避免显示为零。复制保留原字段精度。
- 复制按文字/组件块顺序，含全部返回点/桶或组成数量与占比、时间、单位和缺失标记，不含机器引用/原始 JSON。
- 整条 COMPLETE 回答共享一个评价 ID，纯组件回答也可评价；STOPPED/FAILED 不开放评价。旧 AI 消息评价映射到所属回答，新回答级记录优先。

## 验证与开发入口

开发环境 `/?presentation-preview=1` 使用与聊天相同的实际组件，提供 SOC 折线、同单位三指标功率对比（含正负值）、两区间分组柱图、分时组成堆叠柱图、15 分钟电价阶梯图（含负值及未发布）、每小时电量柱图、家庭用电来源、光伏去向和电池充电来源的明确示例数据，不调用模型或 Plant Tool。
视觉选型与实施记录见[视觉优化记录（未随本版提供）。历史组件快照按当前样式恢复，无需重新取数。

```bash
.venv/bin/python scripts/generate_presentation_types.py --check
.venv/bin/pytest -q tests/test_presentation.py tests/server/test_presentations.py
pnpm --dir frontend test
pnpm --dir frontend build
cd frontend && pnpm exec playwright test --config playwright.presentation.config.ts
```

前端 wire types 从同一 JSON Schema 生成并校验漂移。浏览器 Gate 使用真实 DeepAgent graph、HTTP、SDK 与脚本模型，
覆盖 320/375px、桌面、两个同类组件、键盘/触屏、刷新恢复、反馈和停止。独立服务器端口为 8004/5176，不复用开发服务。
脚本模型将组件之后的文字拆为多个延迟 chunk，验证生成结束前文字已显示，避免整段模型输出掩盖流式缺陷。
真实 Generator/MCP Gate 与独立 PostgreSQL 跨进程 Gate 见实施记录；所有这些检查均不调用 LLM。

### 展示语言

沿用现有中英文支持，不新增语言参数或模型生成文案：服务端根据最近用户消息选择中英文标签，前端根据标签语言显示辅助文案。来源友好名称由前端基于稳定的 from/to 标识映射，覆盖中英文；无法映射时沿用快照标签。历史快照、复制和原始路径保持原值。设计预览的示例文字固定中文。

两区间对比使用不同色相保证区分度：光伏目标为太阳金、基准为蓝；电池目标为深青绿、基准为紫；其他目标为蓝、基准为金。图例以日期标识两组，提示层保留各自实际时间。电价发布时间保留在快照与复制中，不在读数提示层重复展示。
