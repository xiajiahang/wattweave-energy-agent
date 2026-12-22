# WattWeave Energy Agent 系统架构

**Status:** Current

独立 Demo 仅用于本机。浏览器通过同源 /api 访问聊天服务。主 Agent 与分析子 Agent 共用 v9 工具契约，MCP 客户端通过回环 HTTP 调用同一进程内的合成家庭服务。该服务只接受 plant_demo，在工具边界生成示例数据与五类简化诊断。会话、文件和限额均驻留内存，模型请求发送至用户配置的服务。外部服务模式不挂载示例 MCP。详见[运行边界](../guides/standalone-demo.md)。

**Updated:** 2026-10-14

**Scope:** 当前已实现的只读家庭能源 Agent、MCP Tool 栈与确定性评估链路

## 1. 文档职责

本文是当前系统组成、仓库职责、信任边界和数据流的权威说明。它回答“系统由什么构成、各部分由谁负责、信息如何流动”。

以下内容由其他资产负责：

- 产品目标、用户能力和验收要求：
  [PRD](../requirements/home-energy-agent-prd.md)；
- Agent 如何理解、规划、使用 Skill 和 Tool：
  [Agent 设计](../design/agent-design.md)；
- Tool 能力分工见 [Plant 工具能力架构](../design/plant-tool-capability-architecture.md)；
  详细字段和校验见[机器契约](../../shared/home-energy/assets/tool-schemas.json)；
- Skill 知识分层：
  [Skill 知识架构](../design/home-energy-agent-skill-knowledge-architecture.md)；
- 五类固定诊断的代码所有者规格：
  [诊断 Workflow](../specifications/diagnostics/)。
- 免费 Agent 的请求准入、用量与成本控制设计：
  [使用限制与成本控制](../design/home-energy-agent-usage-cost-control.md)。

历史设计和实施计划不再定义当前架构。

后续结构化 UI 的组件所有权和结果引用数据流见
[呈现工具 ADR](decisions/2026-10-04-reference-based-presentation-tools.md)。
其设计原则已对齐，尚未实施，不属于本文以下已实现组件。

## 2. 产品边界与当前实现状态

产品形态是嵌入 WattWeave App 的家庭能源助手。用户进入固定 AI 入口前已经登录并绑定当前家庭 Plant。WATTWEAVE 网关负责认证、Plant 选择和调用级业务上下文，Agent 不重复认证，也不让模型选择 Plant。

当前仓库已经实现：

- 一个 Deep Agents 会话主图，LIVE_MCP 通过原生 `task` 调用家庭能源分析子图；
- 模型不可见的调用级 Runtime Context；
- 每轮 Plant 本地日期与时区注入，精确时钟按需查询；
- 版本化 System Prompt 与 Home Energy Skill；
- 七个只读 Plant Tool 的本地定义与 LIVE_MCP Adapter；
- 六个原子证据 Tool 和一个聚合诊断 Tool；
- 面向评估的四种 Harness Mode；
- PostgreSQL Checkpoint、会话目录与评价表、可配置 LangSmith/Langfuse 接入和确定性测试。

当前仓库提供 CLI、Python Agent factory，以及模拟 App 使用的 FastAPI HTTP/SSE 聊天入口。该入口仍使用开发 token 与静态 Plant 注册表；真实 WATTWEAVE 身份授权尚未接入。

交互式 CLI 和真实 HTTP 服务使用 PostgreSQL 17 的 LangGraph checkpointer。
App 自有表保存会话目录、标题、评价和跨实例 run 租约；不复制聊天消息。
本地 Docker Compose 与生产使用同一数据库介质。自动标题由独立的
`gpt-6-luna` 后台调用生成：首条有效消息准入后立即保存临时标题，正式标题生成不阻塞聊天收尾或主运行租约释放。会话表持久化标题输入、最多 3 次尝试及任务标识，条件写入保护人工标题与删除状态；单实例启动时恢复遗留任务，关闭时有界等待并取消。生命周期见标题生成方案（未随本版提供）。评价只在 App/BFF 保存，不进入 Agent 上下文。
数据库连接、表初始化和 checkpointer setup 在服务启动时完成，失败则拒绝启动。
详见会话安全与持久化设计（未随本版提供）。

Usage Guard 作为 FastAPI 入口内的模块，在 Agent 调用前按 Plant 身份与共享 Redis 计量；V1 不单独部署。当前服务按单实例运行，旧进程停止后，启动阶段恢复新格式遗留请求，恢复失败则不开放入口；详见[重启恢复决策](decisions/2026-10-01-usage-guard-restart-recovery.md)。模拟 App 链路已接入准入、流式结算和超限提示；真实网关授权与账单对账尚未实现，详见实施记录（未随本版提供）。

当前 Tool Service 与 Data Generator 构成可重复的开发和评估栈：Generator 生成测试场景与 Fixture，Tool Service 从测试存储中读取并提供 MCP Tool。它们证明 Tool 契约与确定性诊断链路，不代表真实 IoT 云平台接入已经完成。

## 3. 顶层架构

```text
产品集成边界
┌─────────────────────────────────────────────────────────────┐
│ WattWeave App / authenticated gateway                           │
│ - 登录态与当前 Plant 已确定                                  │
│ - 发送用户消息                                               │
│ - 提供 user_id、plant_id、Plant timezone                     │
└──────────────────────────────┬──────────────────────────────┘
                               │
                               │ message + trusted runtime context
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ wattweave-energy-agent                                          │
│                                                             │
│  System Prompt + Plant-local date and timezone               │
│  global policy/index + on-demand knowledge & task Skills      │
│  Main Agent ── native task ──► Analysis subagent              │
│                         │                                   │
│                         │ read-only Tool calls               │
│                         ▼                                   │
│  PlantMcpAdapter injects runtime plant_id                    │
└──────────────────────────────┬──────────────────────────────┘
                               │ MCP / read-only Tool request
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ wattweave-plant-tool-service                                    │
│ - contract validation and bounded reads                      │
│ - six primitive evidence Tools                               │
│ - diagnose_plant_behavior deterministic workflows            │
└──────────────────────────────┬──────────────────────────────┘
                               │
                  ┌────────────┴────────────┐
                  │ current evaluation path │ future product path
                  ▼                         ▼
┌──────────────────────────────┐   ┌───────────────────────────┐
│ Fixture database             │   │ WATTWEAVE IoT/cloud data      │
│ generated test documents     │   │ Agent-friendly platform   │
└──────────────▲───────────────┘   │ APIs (not wired here yet) │
               │                   └───────────────────────────┘
               │ compile / validate / activate
┌──────────────┴──────────────────────────────────────────────┐
│ wattweave-plant-data-generator                                  │
│ scenarios + validators + independent diagnosis Oracles      │
└─────────────────────────────────────────────────────────────┘
```

## 4. 仓库与所有权

| 仓库 | 当前唯一职责 | 不负责 |
|---|---|---|
| `wattweave-energy-agent` | 对话 Agent、System Prompt、Runtime Skill、规范 Tool Contract、MCP Adapter、Agent 与评估集成 | 设备协议实现、Fixture 生成、确定性诊断决策树 |
| `wattweave-plant-tool-service` | MCP 服务、输入/输出校验、只读数据选择、五类确定性聚合诊断 | 用户对话、自然语言总结、场景期望生成 |
| `wattweave-plant-data-generator` | 场景 DSL、Tool-ready Fixture、物理/时间/Schema 校验、独立诊断 Oracle | Agent 推理、MCP 服务运行时、生产 Plant 数据 |

三个仓库保持独立。Agent 仓库中的
`shared/home-energy/assets/tool-schemas.json` 是 Agent-facing Tool Contract 的规范来源；消费者通过同步脚本获得固定副本，并用 manifest/hash 测试防止漂移。

## 5. 信任和身份边界

### 5.1 网关拥有身份

WATTWEAVE 网关向每次调用提供：

```python
AgentRuntimeContext(
    user_id=...,
    plant_id=...,
    timezone=...,
    conversation_id=...,
)
```

这些字段是可信运行时依赖：

- `user_id` 用于用户/会话隔离；
- `conversation_id` 由服务端校验聊天所属关系后提供，用于过程文件隔离，不进入模型；
- `plant_id` 由 Adapter 注入内部 Tool 请求；
- `timezone` 用于将 Agent 时钟转换为 Plant 本地时间，也随本轮日期进入模型。

模型不能查看或替换 user_id/plant_id，也不能通过用户文本替换可信时区。用户文本中的 Plant ID 或设备 ID不能覆盖 Runtime Context。

### 5.2 身份绑定不是重复认证

Agent 位于已认证网关之后，不再次实现用户认证或 Plant 授权。模型边界上的身份绑定用于防止用户内容、检索内容或模型输出改变当前 Plant，不替代上游访问控制。

当前 Fixture Tool Service 还使用进程配置约束测试会话 Plant，这是开发栈的安全边界，不是未来多租户生产协议。

### 5.3 模型可见的动态上下文

System Message 的动态部分只有本轮开始时的 Plant 本地日期和时区：

```markdown
## Current Plant Date

Date: 2026-09-20
Timezone: Asia/Shanghai
```

日期来自 Agent 运行时自己的时钟，经 Runtime Context 中的时区转换，并在用户 turn 内固定。精确时间由 Agent 本地只读 `get_current_time` 按需提供；它不经 Plant MCP。Runtime Context 不向 System Message 注入完整 App Context。详见[日期与时钟 ADR](decisions/2026-09-29-date-anchor-and-clock-tool.md)。

## 6. Agent Runtime

`create_home_energy_agent()` 构建一个 Deep Agent，主要组成如下：

| 组件 | 当前实现职责 |
|---|---|
| Chat model | OpenAI-compatible `ChatOpenAI`，当前默认 gpt-6-sol / low；模型由配置选择 |
| Base System Prompt | `agents/home-energy-agent/system-prompt.md` |
| Resident domain context | 含最小执行约束的 System Prompt 与同目录 knowledge-index.md，合并为一个 System Message；无常驻七步流程 |
| Task Skills | LIVE_MCP 由分析子图按需读取 Analysis Skill，主图发现 Advice Skill |
| Shared knowledge | `shared/home-energy/references/`；不再有通用 SKILL.md |
| Filesystem backend | CompositeBackend 默认根为会话 StoreBackend；固定 Skill 路径和 `/shared/` 显式挂载共享文件系统；模型文件工具只读；框架产物根 `/artifacts` |
| Runtime context | `AgentRuntimeContext` |
| Checkpointer | 交互式入口使用 PostgreSQL Saver；确定性单元测试可注入 `MemorySaver` |
| Store | HTTP 使用 AsyncPostgresStore、CLI 使用 PostgresStore，按用户＋Plant＋conversation_id 保存过程文件；单元测试和 Suite 使用独立 InMemoryStore 并导出快照，不作为生产持久化 |
| Plant Tool Adapter | 从机器契约生成 Tool，并在执行时注入 `plant_id` |
| Middleware | 当前时间、只读身份防护、LIVE_MCP 瞬时工具故障的有界重试、[主图 DAG 待办校验](../design/agent-design.md#51-dag-任务规划)、证据软校验，以及评估模式专用捕获器 |

会话、Agent state 和过程文件可跨进程恢复。HTTP 删除聊天先持久标记删除中，阻止新运行；依次清理 Checkpoint、Store namespace 和业务记录，失败保留标记供原删除请求重试。运行中的聊天拒绝删除。自动保留期尚待数据治理确认，当前不运行定时删除。

分析委派与上下文继承见[原生任务委派 ADR](decisions/2026-11-13-native-analysis-task.md)。

上下文分层的取舍见[ADR](decisions/2026-09-26-domain-context-layers.md)。
当前运行时已完成开发；模型质量的覆盖与验收以评估记录为准。

过程文件存储、隔离、路径与权限的完整规则见
[会话产物存储决策](decisions/2026-10-01-conversation-artifact-storage.md)。
查看模块装配和各类文件的存储介质、读写能力，见
[文件系统 ASCII 图示与能力表](decisions/2026-10-01-conversation-artifact-storage.md#文件系统介质与能力图示)。

## 7. Tool 边界

Agent 本地 Tool Contract `9.0.0` 定义七个只读能力；有符号时序、区间比较、组成与价格序列已实施，三仓机器契约已同步，生产接入与模型效果待验收：

1. `get_plant_context`
2. `get_plant_snapshot`
3. `get_plant_configuration`
4. `get_plant_timeseries`
5. `get_plant_events`
6. `get_plant_statistics`
7. `diagnose_plant_behavior`

模型输入 Schema 不包含 `plantId`。Adapter 把 Runtime Context 中的 `plant_id` 转换成服务请求的 `plantId`，并在请求前后执行 JSON Schema 校验。

原子 Tool 返回 Agent-friendly、平台归一化的证据，不暴露设备物模型、网关拓扑或供应商字段。聚合 Tool 返回最少充分的诊断 outcome、decisive findings 和 missing evidence，不返回完整内部决策轨迹。

系统保持只读。控制请求不会被模拟、排队或执行；真正的控制能力需要单独的产品、安全和授权设计。

## 8. 三条主要请求路径

### 8.1 通用知识

```text
user message
  -> System Prompt
  -> progressively loaded Skill knowledge
  -> household-language response
```

不需要当前 Plant 事实时不调用 Plant Tool，也不暗示已查看当前家庭状态。

### 8.2 Plant 查询与分析

```text
user message
  -> Agent resolves goals and required evidence
  -> minimum primitive Plant Tool calls
  -> Adapter injects trusted Plant identity
  -> Tool Service returns normalized evidence
  -> Agent validates time/quality/units and explains
```

原子 Tool 用于当前状态、设置、历史、事件、统计和非固定分析。平台已经能确定的对齐、生命周期、比较准备度和产品规则应在 Tool 层完成，避免模型重复确定性计算。

### 8.3 五类固定诊断

```text
user message
  -> Agent selects diagnosticType + observation/interval time
  -> diagnose_plant_behavior
  -> Tool Service executes the code-owned workflow
  -> bounded structured result
  -> Agent translates the result without replacing its cause
```

支持的类型为：

- `ESS_NOT_CHARGING`
- `ESS_NOT_DISCHARGING`
- `UNEXPECTED_GRID_IMPORT`
- `UNEXPECTED_GRID_EXPORT`
- `LOW_PV_GENERATION`

固定诊断的证据顺序、质量门、原因选择、子流程和停止条件属于 Tool Service。Agent 只负责识别类型/时间和用户表达。

## 9. Fixture 与确定性验证架构

Data Generator 从 YAML 场景生成六类 Tool-ready 文档：

- context
- snapshot
- properties
- history
- events
- statistics

编译链路执行 Schema、物理能流、时间、事件生命周期和诊断语义校验。独立 Oracle 给出诊断预期；它不能调用 Tool Service 的诊断实现来生成自己的期望。

Tool Service 读取激活的测试 Fixture，向 MCP 客户端提供与机器契约一致的结果。跨仓库集成测试验证：

```text
scenario
  -> validated fixture bundle
  -> isolated database
  -> real MCP server
  -> Agent Adapter / aggregate diagnosis call
  -> deterministic contract and outcome assertions
```

这条链路不调用 LLM，因此可以先证明数据、契约与确定性逻辑，再单独评估模型的 Tool 选择和回答质量。

## 10. 评估与可观测性位置

本轮 LangSmith 原生 full-turn 执行接入复用生产 Agent factory，每次创建独立 checkpoint、Store、conversation 和可信测试现场。Dataset 标准及参考事实仅供平台 Judge；固定 user/assistant 前缀与本轮问题进入 Agent。平台绑定 Judge 异步保存 Feedback，SDK 不重复评分。S01 已有真实模型试点；通用入口目前覆盖除 D05 外的 46 例，首次批次遇到上游模型配额限制，未形成质量基线。人工 Annotation Queue 用于执行后的复核与 Judge 校准。入口及当前状态见 Dataset 说明（未随本版提供）。

WATTWEAVE Eval Suite 是 Agent 仓库内独立的开发执行链：冻结 Case/环境/资产 → 隔离 trial 的生产 Agent graph → 保存 Outcome → 独立 Code/Judge 评分 → 回归与门禁。只有 Prompt、skills/shared、用户历史和运行时 Tool 结果进入被测 Agent；Gold 与判分规则供评分端使用。每个 trial 独立 MemorySaver、过程文件和 fixture 数据库，正常结束快照可在新 trial 读回后续测。可选观察 middleware、Adapter callback 和 MCP wrapper 记录各自边界；默认生产装配保持原行为。

Suite 当前使用本地进程与文件产物，支持 ANSWER_ONLY/LIVE_MCP。Response 与 Safety 基于同一逐项判定分别汇总；HTTP、自动标题、日志和生产授权不由该 runner 验收。工程脚本模型运行证明链路，真实模型质量仍待用户验收。当前操作见[Suite 使用说明](../../evals/home-energy-plant/suite/README.md)和验收清单（未随本版提供）。

Eval Workbench 是独立的本地开发服务与 Web 入口，读取已注册 Suite 产物、复用校验与人工裁决，新增内容指纹绑定的标准修订、审核分组和进度记录。它不接入生产聊天 API、模型上下文或设备控制边界，也不拥有新的自动评分链。服务与追加文件的取舍见 [Workbench ADR](decisions/2026-10-05-local-eval-workbench.md)；当前使用与写入协议见 [Workbench 规格](../design/eval-workbench.md)。

评估分层、数据集/Gold 治理与执行阶段的待审核方案见评估体系架构设计稿（未随本版提供）；它不改变以下已实现的 Harness 能力。

Agent Harness 提供四个模式：

| Mode | 作用 |
|---|---|
| `ANSWER_ONLY` | 无 Plant Tool，评估领域知识回答 |
| `ROUTING_ONLY` | 暴露单目标分类结果，仅用于评估 |
| `INTERCEPT_FIRST_TOOL_CALL` | 注册 Tool 定义并截获首次调用，不执行服务 |
| `LIVE_MCP` | 通过 Adapter 调用真实 MCP Tool |

Harness Mode 是评估和集成装配方式，不是用户 Intent Router，也不定义生产业务流程。

生产追踪通过 `TRACING_PROVIDER` 选择 LangSmith 或 Langfuse；配置、采集入口和生命周期见 [追踪平台规格](../design/tracing-observability.md)。中间件还会收集 red-line 事件、Tool calls、路由捕获或首次 Tool 截获等评估产物。当前 EvidenceValidator 只对模型输出的纯 JSON 结构进行软校验；它不应被描述为所有自然语言回答的强制事实验证器。

### 10.1 追踪启动与证据关联

Agent factory 在模型构建前按 Settings 初始化所选 provider，覆盖 CLI、HTTP 与直接 Python 装配入口；LangSmith 使用标准环境变量，Langfuse 使用绑定 graph 的 callbacks，独立标题调用追加 callback。生产配置切换需要重启；HTTP回答到LangSmith根run的映射由App业务库旁路保存，不进入模型上下文；用户评价以App记录为准，与持久化同步待办同事务写入；本项目HTTP后台任务按回答映射将其异步同步为LangSmith用户Feedback副本。平台不可达不阻塞聊天或评价接口；细节由追踪平台规格维护。其他provider与观测turn关联另行实施。Suite/pipeline 显式固定 LangSmith，评估平台未迁移。Suite 的真实 driver 默认开启；缺少追踪密钥在模型调用前失败，工程 scripted driver 关闭远程追踪。标准 LangChainTracer 记录独立 turn root，Suite 保存 run/case/trial/turn 对应关系；本地不可变 Outcome 仍是评分事实来源，LangSmith 供平台检查。限时 flush 与远端完成读回分开，不从“开启”推断“上传成功”。配置和逐轮验证入口见 [Suite README](../../evals/home-energy-plant/suite/README.md) 与用户验证包（未随本版提供）。

Suite 的 trial 隔离同时覆盖框架 thread 标识和 checkpoint/文件存储。评测装配为每个 trial 分配独立 thread 前缀，同一 trial 的连续 turns 共用 thread；快照续测使用新 thread 并记录来源。该前缀由可信 harness 传给 factory，不改变 user/Plant 的业务绑定，也不由用户输入或 invocation config 决定。

## 11. 当前非目标

当前架构不声明已经具备：

- 设备写入或控制 Tool；
- 已接入真实 WATTWEAVE 身份授权的生产 App HTTP/BFF 接口；
- 真实 IoT 云平台数据接入；
- 多租户 Tool Service 会话协议；
- 生产级持久化、恢复和长期记忆；
- 任意诊断类型的确定性 Workflow；
- 由 Intent 一对一路由的传统 Agent；
- 已通过的 LLM 端到端质量门。

这些能力需要独立设计、实现和评估，不应从当前 Fixture/MCP 测试链路推断出来。

## 12. 维护规则

模块、信任边界、仓库职责或数据流发生变化时更新本文。Agent 内部策略变化更新
[Agent 设计](../design/agent-design.md)。版本、分支、资产入口和跨仓库兼容状态由后续的
`project-context-index.md` 维护，本文不复制阶段性 commit 清单。

## 13. 引用式 UI 呈现

LIVE_MCP 额外注册两个本地只读呈现工具：趋势和能源组成。Adapter 在 Plant 契约校验后将可呈现结果保存为当前会话的固定快照，模型提交引用与必要选择；呈现执行器仅映射这些原事实，不另查 Plant 或重算领域值。独立呈现契约为 `shared/home-energy/assets/presentation-schemas.json`，Plant Contract 保持 9.0.0。

PostgreSQL Store 在可信 user/Plant/conversation 下分别保存领域结果、组件快照和回答 manifest；文字仍由 checkpoint 拥有。模型只读证据视图从领域快照生成，卸载仍由现有文件中间件执行。服务端先保存回答位置与组件，再通过 SDK custom 通道发送事件；GET state 附轻量 manifest，受相同授权的 GET presentations 恢复保存的组件。删除会话一并清理三个 namespace。前端使用同一 reducer 恢复实时/历史块；当前规格见[呈现工具](../design/ui-presentation-tools.md)，确定性验收见实施记录（未随本版提供）。

### 工具执行进度传输（2026-10-05）

HTTP/SSE 从现有 LangGraph 原生 tasks 流投影 tools 节点的开始与结束事件；只传任务 ID 和工具名称，不传任务上下文、参数、结果或错误详情。前端依据在途任务集合显示并行工作的单行进度；消息中的未完成工具参数不作为执行依据。该临时反馈不写入模型历史或持久化，不增加 Agent 等待或浏览器回执。体验由 [移动端聊天 UI](../design/mobile-chat-ui.md)维护。

## 模型观测数据流

HTTP 聊天入口在配置开启时创建逐轮模型采集器，通过 callback 观察主 Agent 和历史压缩；独立后台标题任务使用单独采集器与用途为 title 的观测记录，避免并发修改聊天轮次汇总。
观测记录保存在 App 自有 PostgreSQL 表，与会话外键关联、删除时级联清理；不写入 checkpoint，
不进入模型上下文，也不替代 Usage Guard。调试读取沿用会话鉴权与所有权检查，关闭时隐藏历史观测。
详细配置、时间口径、输入估算边界和界面语义由[模型调用观测规格](../design/model-observability.md)拥有。
