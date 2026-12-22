# WattWeave Energy Agent 设计

**Status:** Current

[独立 Demo](../guides/standalone-demo.md) 复用 LIVE_MCP、Skill 与子 Agent，使用固定开发身份。为兼容自选模型，Demo 省略推理强度参数，标题使用本地回退规则。生产模型与标题策略保持原配置。

**Updated:** 2026-10-07

运行时资产版本由 [项目上下文索引](project-context-index.md#3-当前兼容版本)维护。
[当前 System Prompt](../../agents/home-energy-agent/system-prompt.md)与其版本化审查副本一致，
历史演进见 [Prompt changelog](../../agents/home-energy-agent/CHANGELOG.md)。
当前版本已完成开发；模型质量由评估与人工验收证据分别确认。

## 1. 职责与权威资产

本文维护 Agent 的上下文、规划、Tool 使用和回答机制。系统所有权见
[系统架构](../architecture/system-architecture.md)，产品范围见
[PRD](../requirements/home-energy-agent-prd.md)，资料组织见
[上下文与 Skill 架构](home-energy-agent-skill-knowledge-architecture.md)。

运行资产：
[基础政策](../../agents/home-energy-agent/system-prompt.md)、
[知识索引](../../agents/home-energy-agent/knowledge-index.md)、
[分析方法](../../skills/home-energy-analysis/SKILL.md)、
[建议方法](../../skills/home-energy-advice/SKILL.md)、
[工具契约](../../shared/home-energy/assets/tool-schemas.json)。

免费服务的[使用限制与成本控制](home-energy-agent-usage-cost-control.md)由网关在调用 Agent 前执行；
额度、成本和超限判断不属于模型规划、Prompt、Skill 或 Plant Tool。

## 2. 主 Agent、专项分析与信任边界

`create_home_energy_agent()` 装配一个 Deep Agent、模型、上下文、Tools、
middleware 与会话状态。LIVE_MCP 使用原生 `task` 委派复杂分析给
`home-energy-analysis`，主 Agent 保有用户对话和最终回答。其他模式沿用直接执行。

网关提供调用级 `AgentRuntimeContext(user_id, plant_id, timezone, conversation_id=...)`。
user_id/plant_id/conversation_id 不进入模型；timezone 用于换算本轮日期和按需时间，并随日期进入 System Message。
用户文本不能替换身份。模型无当前页面、选中指标或 UI 时段可供猜测。
配置、币种等家庭事实从对应 Tool 获取。

## 3. 上下文装配

一个 System Message 的固定正文按顺序组合：

1. 配置的 System Prompt 文件：六项全局政策，加载时去掉标题/版本；
2. 同目录 `knowledge-index.md`：六类产品知识和数据解读入口。

不再装配 operating-guide.md，即使部署目录仍有旧文件也不读取。

缺失或空文件明确失败，不回退到隐藏的默认正文。Prompt 模块共同版本化，
并不额外创建 System Message。模型只读到行为内容，不读 changelog/计划。

LIVE_MCP 主图通过 Skills middleware 发现 Advice Skill，分析子图按任务指令读取 Analysis Skill。其他模式保留原有 Skill 索引。
CompositeBackend 默认根为会话 StoreBackend，现有 Skill 目录按固定虚拟路径显式挂载，`/shared/` 映射 `shared/`；
部署可分别配置 `WATTWEAVE_AGENT_FS_ROOT`、`WATTWEAVE_AGENT_SHARED_ROOT`。
Skill 专属资料在自身目录，共享资料在 `shared/home-energy/`，使用绝对虚拟路径引用。
共享目录不是 Skill 发现入口；知识正文可从常驻目录直接获取。
docs/evals/tests/维护记录不在模型文件系统内。
模型仅有 ls/glob/grep/read_file，公开文件权限拒绝所有写入。框架内部仍可写入 `/artifacts`，文件属于当前聊天，不作为跨聊天记忆；历史证据仍需判断时间与适用范围。

工具结果卸载与消息摘要已显式配置；确定性验证通过，模型效果待用户验收。
英文摘要模板为 `summary-prompt.md@1.0.0`，仅用于内部摘要调用。参数关系、ASCII 流程见
[上下文压缩决策](../architecture/decisions/2026-10-03-context-compaction-configuration.md)。

## 4. 当前时间

`CurrentTimeInjector` 将本轮开始时冻结的 Plant 本地日期与 IANA 时区追加到唯一 System Message；同日不同轮和同一轮多次模型调用使用相同的日期层。精确钟点由 Agent 本地只读 `get_current_time` 按需提供；它不属于七个 Plant MCP Tool。工具检测到跨越本轮日期时才附加标记。详细取舍见[日期与时钟 ADR](../architecture/decisions/2026-09-29-date-anchor-and-clock-tool.md)。

自然语言时间按 Plant 时间理解；模糊时段选合理窗口并向用户披露实际范围。
最近 N 天含今天，未结束周期不自动与完整周期可比。查询窗口不等于现象持续时间。

## 5. 全局约束与专项方法

System Prompt 只提供跨任务执行约束，不再定义七步通用 SOP。
回答前结合当前请求与对话判断范围，仅支持 WATTWEAVE 家庭能源系统及其使用；
按任务判断范围，品牌、能源相关性或主题与 WATTWEAVE 能力重叠本身不足以纳入范围。
通用概念必须服务于已成立的范围内问题，不能通过末尾附加 WATTWEAVE 关联来承接范围外任务。
能力覆盖状态、设置、能源数据、电价、事件查询、趋势对比、支持的诊断解释及用能建议。
网页搜索/访问、设备控制与联系支持不可执行；澄清动作请求前先判断能力，
不可执行时只说明相关限制，不索取无法使该动作可执行的输入。建议联系支持不等于执行联系。
通用能源概念仅用于回答范围内的问题。范围外请求只简短说明范围，
不解释实体内容或改写为 WATTWEAVE / 通用家庭能源建议；混合请求只处理范围内部分。
紧急安全响应仍优先。
多目标复用适用证据，依赖查询先后执行，独立查询可以并行。
歧义与失败归 Safety and Failure Behavior；不能因 App 属于能源领域就补出未知主体。

复杂分析和个性化建议分别由两个 Skill 提供任务方法。Claim-first Planning
作为专项方法的设计原则：先明确需要回答的问题或决策，再取得相关证据，
不是每个请求必须生成的计划或全局标签。专项方法由各自 Skill 拥有。

工具说明足够的简单查询直接执行；WATTWEAVE 产品语义需要时读取知识；
开放式分析通过 `task` 委派，由子图按需读取 Analysis Skill。个性化决策由主图按需加载 Advice Skill；主图可复用子图的分析证据。
后续调用须能解决明确且重要的缺口。目标回答或剩余缺口无可安全解决能力时停止。

### 5.1 DAG 任务规划

LIVE_MCP 主 Agent 可以用 `write_todos` 维护会话中的完整计划。同一会话后续请求沿用已保存的计划，可通过提交整表更新或清空。简单查询直接执行。分析子 Agent 通过原生 `task` 接收委派目标与必要证据，主 Agent 根据子 Agent 或其他 Tool 返回的结果更新待办。待办更新计入主图现有的模型调用上限。

每项待办包含稳定的 `id`、`content`、`depends_on` 和 `status`。状态为
`pending`、`in_progress` 或 `completed`。前置依赖未满足的任务保持
`pending`，多个依赖已满足的独立任务可同时处于 `in_progress`。

中间件在提交前拒绝空白或重复 ID、重复依赖、自依赖、悬空引用和依赖环。进行中或已完成的待办，其前置任务必须已在上一版计划中完成，并在候选计划中保持完成。待办可以按需调整，只要更新后的计划满足这些依赖约束。

每次模型响应最多提交一张完整待办表。全部校验通过才替换计划，校验失败时仅返回工具错误，上一版计划保持原样。计划校验只覆盖待办变更，Tool 是否执行及结果如何解释由 Agent 的现有运行路径决定。取舍见 [DAG 任务规划 ADR](../architecture/decisions/2026-11-13-dag-task-planning.md)。

## 6. Tool 与平台所有权

| 事实需求 | Tool |
|---|---|
| 静态名称、时区、币种、系统规格 | get_plant_context |
| 最新分组功率、方向、SOC、当前能流 | get_plant_snapshot |
| 当前策略、共享 SOC 截止、功率上限、每日计划 | get_plant_configuration |
| 历史功率/SOC 曲线与全源摘要 | get_plant_timeseries |
| 区间事件及生命周期 | get_plant_events |
| 周期量、比较、时段特征、价格证据 | get_plant_statistics |
| 五类固定现象的有界诊断 | diagnose_plant_behavior |

模型只看到业务参数；Adapter 注入 plantId 并校验输入输出。
[工具能力架构](plant-tool-capability-architecture.md)维护详细分工。

五类固定现象为不充电、不放电、意外购电、意外送电、低 PV。
Agent 选择类型和时点/区间，平台负责前提、质量、决定性原因、子流程与终止结果。
区间原因不得从局部扩大到整段；未观察到现象不是全系统正常。
证据不足、冲突或无有效基准是业务终止，不是重跑原子工具的理由。
独立目标可取其他数据，不得借此覆盖诊断。

区间来源或去向请求按需使用统计工具的 `composition`；总量请求不自动增加组成查询。参数、枚举、单位和符号在实际模型可见工具描述与输入 Schema 中明确，规范契约为唯一语义来源。接口边界见[工具能力架构](plant-tool-capability-architecture.md)。

SUMMARY/DETAIL 由模型结合请求、对话及已有证据选择；大范围概览可定位后下钻，明确时段可直接查细节，证据充分即停止。统计 TIME TREND 的 DAY/HOUR/MINUTE 是累计分桶粒度，与内容详略独立。具体接口见工具能力架构。

## 7. 证据、安全与回答

模拟 App/BFF 在调用 Agent 前验证单条纯文本输入、2,000 字长度和 16 KiB
请求体上限。用户消息按原文进入 checkpoint，并在本人会话中按原文回放。
当前版本关闭 PII middleware 与 HTTP/CLI、标题、反馈路径的脱敏转换。隐私检测辅助函数保留，但不接入运行链路。
HTTP/SSE 实时转发 messages token 事件及 values 状态；最终 values 为完整回答依据，不再重复发送整条 messages 事件。
标题在首条有效消息准入后立即保存确定性临时标题，并在独立后台任务中仅读取该消息前 1,000 字符生成同语言的主题或目标标题。最多尝试 3 次，失败在后续准入轮次重试，成功后停止；标题和评价均不进入主 Agent 上下文。具体生命周期见标题生成方案（未随本版提供）。

按结论验证时间、单位、统计口径、可用性与范围。保留平台返回的能流、
比较、诊断和 KPI，不重算控制器或结算逻辑。配置不证明行为，代表点不等于
完整统计，相关不证明因果，缺失/错误不等于零或设备故障。
支持强度随结论表达，不强制每个回答生成分类/置信度/envelope。

权限/不支持不重试；已知参数纠正与可能改善答案的刷新仍由模型在同一范围内有界处理。
LIVE_MCP 模式由 Agent 工具执行层对瞬时服务故障做至多一次自动重试；
Tool Service 的原始错误继续按完整契约校验，模型接收的错误不含
`retryable`、`retryAfterSeconds`。诊断业务结果不进入自动重试。

物理危险先回应安全距离和合适支持，不等待取数，不给维修、复位、隔离操作。
控制只读，不声称已发送/排队/计划/完成；仅在用户请求设备控制时说明操作限制。
App 导航目前不支持；设备控制边界不包含操作入口引导。

按用户所问确定回答范围；描述性查询只描述数值、变化和时间，除非用户请求，不扩展到原因、诊断或建议。
所请求的答案完整后立即结束。
内部核查证据；仅在限制导致所请求的答案无法给出或需要限定时说明。
不汇报常规检查，不预答后续问题，不纠正用户未表达的假设。
使用用户语言和日常家庭用语；保留单位、相关时间范围及当前读数的数据时间。
全部重要目标都需回应，
不暴露内部文件、Tool、机器代码、身份、凭据或私有推理。

前端呈现遵循[移动端聊天 UI](mobile-chat-ui.md)：主聊天页展示用户问题、最终回答与简短运行状态；内部工具与任务明细保留为开发组件，不进入主聊天页。

UI 呈现工具采用“领域结果引用 + 必要的有序筛选”的设计，首版范围与规则已获实施授权；两个本地工具已在 LIVE_MCP 注册，HTTP 与前端接入已完成，确定性链路通过，模型效果待验收。模型按当前问题选择必要组件，文字表达结论、组件承载数据细节，避免重复复述和范围扩展；简单问题可只用文字。展示与模型已获得的领域证据保持同一快照和口径，不要求模型重传原始数值和时间序列；数据映射与排版由服务端和前端负责。领域结果的理解和诊断解释由 Agent 负责，以普通回答表达；关键数值和比较也通过普通回答表达；首版仅提供趋势和组成呈现工具，不设置指标摘要卡片或专用诊断组件。当前工具、事件、历史恢复和验收入口见[呈现工具规格](ui-presentation-tools.md)。组件、数据引用与展示语义由[呈现工具 ADR](../architecture/decisions/2026-10-04-reference-based-presentation-tools.md)拥有。

## 8. Middleware、模式与状态

所有模式：CurrentTimeInjector、EvidenceValidator。
后者只软校验可解析结构化回答，不是所有自然语言事实的验证器。

| Mode | Plant tools | 特殊职责 |
|---|---|---|
| ANSWER_ONLY | 无 | 知识评估 |
| ROUTING_ONLY | 无 | 注入开发侧旧单目标词汇并捕获 JSON |
| INTERCEPT_FIRST_TOOL_CALL | 七个 stub | ReadOnlyGuard + 首次调用截获 |
| LIVE_MCP | 七个 MCP-backed Tool | ReadOnlyGuard + 契约校验 Adapter + 专项分析委派 |

旧分类资料只在 ROUTING_ONLY 由 harness 注入，生产上下文不含它，也不扩大文件根。
这仍是遗留开发评估，不是新架构的生产路由。

HTTP thread_id 是服务端已验证所属关系的聊天标识，同时作为可信 conversation_id 进入文件 namespace；CLI 交互要求显式 conversation_id。交互式入口使用 PostgreSQL Checkpoint 和 Store；默认单元测试装配使用内存。直接 Python handle 未指定聊天时分配该 handle 的临时文件身份，不承诺跨进程恢复。
Eval Suite 在可信 factory 装配时添加 trial 独立前缀，隔离框架 thread 和平台分组；身份绑定不变，普通调用的 config 不能覆盖 thread。多轮与快照续测的标识规则见 [Suite README](../../evals/home-energy-plant/suite/README.md)。
AgentResponse 暴露用户回答、可选结构化结果、Tool calls、red lines 和评估捕获。
内嵌 think 段不作为最终用户文本；追踪可配置 LangSmith/Langfuse，不向模型注入平台信息或密钥，详见 [追踪平台规格](tracing-observability.md)。

## 9. 版本、评估与限制

单次用户 turn 使用 `ToolIterationLimit` middleware 限制主 Agent 模型探索轮次。
`max_tool_iterations` 默认 `8`，可通过环境变量 `MAX_TOOL_ITERATIONS` 配置为正整数。
前 8 次主模型调用保留正常工具选择；若仍需继续，第 9 次通过
`request.override(tool_choice="none")` 禁止工具，沿原图自然输出文本并结束。
同次模型输出的多个工具算一轮；工具失败后的下一模型调用算新一轮，
SDK 内部重试、历史摘要和自动标题不额外占主循环轮次。
计数保存在各图的 state，每次 invocation 重置；主图和分析子图分别应用同一配置。委派通过 LangGraph Runtime 继承可信上下文，分析报告通过 `task` 交回主图。
不增加收尾提示词、图外模型调用或业务 `recursion_limit`。该限制不保证
问题全部回答，也不是工具总数、总时长或费用上限。设计与验证记录见
执行上限提案（未随本版提供）。

不可恢复异常由运行入口记录日志并发送独立 `error` 事件，随后结束本轮。
尚未输出回答时提示“本次处理遇到问题，暂时无法完成，请稍后重试。”；
已输出文本或有效回答卡片时提示“本次处理遇到问题，回答尚未完成，请稍后重试。”。
前端保留已有内容、显示错误并结束加载；固定提示不生成 `AIMessage`，不写入模型历史。
未收到终结事件的连接中断也使用固定提示，主动取消不显示失败。
失败后的未完成工具调用以中断错误结果补齐检查点，已完成结果保留；
修复失败只记内部日志，不覆盖原始错误。存储不可用时无法保证下一轮立即可用。
LIVE_MCP 的暂时性 Plant 工具错误仍自动重试一次；耗尽后返回工具错误结果，
由模型继续处理，不进入整轮失败。设计及验证记录见
不可恢复错误处理提案（未随本版提供）。

LIVE_MCP 提供两个本地呈现工具，详见[呈现工具规格](ui-presentation-tools.md)；真实模型选择质量仍待验收。版本与仓库兼容状态以 [项目索引](project-context-index.md)为准。
上下文架构取舍见 [上下文分层 ADR](../architecture/decisions/2026-09-26-domain-context-layers.md)。

本地检查证明组合、注册、边界和契约，不证明模型按流程执行。
Full-turn评估适配器分别记录Plant工具返回和本地呈现工具的实际返回；
呈现结果通过每次调用独立的回调采集，保留成功与已处理错误，不以调用名称代替执行结果。
评估上下文遗漏执行证据时，先排查采集链路，再判断业务回答；不能将采集遗漏直接归为Agent质量失败。
线上监测投影1.1.0在当前用户消息ID匹配后，从同一根Run的输出历史保留conversation_prefix；无可核验ID时回退真实输入前缀。历史消息保留原类型与工具关联，当前轮工具字段不混入历史，历史读数不自动视为当前有效证据。
历史运行的补充证据须来自同次Trace，保留原输出及补充来源；实现入口为
`src/wattweave_energy_agent/evaluation/langsmith_full_turn.py`。
后续对比固定案例、模型、推理强度、时间、Fixture、Judge，并记录调用、延迟、
token/缓存及成功成本；先小样本再全量，并发不超过 2。
既有 M03 等问题须经复测才能关闭，不改 Gold 迁就结果。

当前不提供设备控制与跨会话记忆；平台确定性算法由 Tool Service 拥有。
正式身份与数据接入、模型质量验收的后续范围见 开发检查点（未随本版提供）。

## 模型调用观测

HTTP 聊天可通过配置启用主模型的 reasoning summary、逐调用 TTFT 与输入 token 组成采集。
摘要以独立调试数据展示；公开回答排除推理块，模型历史仍保留必要的协议回放项。
输入来源追踪与 token 估算不增加模型可见上下文；历史压缩和标题按独立用途记录。
默认关闭，配置与采集口径见[模型调用观测规格](model-observability.md)。

### 分析回答范围（2026-10-15）

分析 Skill 在内部核验实际采样覆盖，仅当限制影响用户所问答案时说明。支持当前问题的相关时段、点位及指标对照可以保留；回答完成后停止，不追加无关核查、用户未请求的原因限制或优化建议。具体运行指令由分析 Skill 维护。

2026-10-15 分析 Skill 的发现筛选以当前用户问题为准，查询过的指标、空结果或未知项不自动进入回答；回答以证据、对照和解释支持结论，仅说明影响当前结论成立或含义的限制。

分析 Skill 的专项回答条款集中维护在 `Specific response rules` 区块；家庭负载分析仅在用户询问具体电器时讨论电器归因，否则不主动推测电器或解释无法识别的原因。

描述状态和变化不自动附带原因未知说明；仅在用户询问原因，或需限定回答中的因果判断时讨论原因不确定性。具体条款由分析 Skill 维护。

2026-10-16：官网产品资料请求仍不执行网页访问；公开版说明访问限制，不虚构产品链接，不声称已核实最新内容。拒绝后的简短支持范围引导允许保留，不实际展开未经请求的话题。

描述性请求的回答范围也约束“无法确定原因”的主动说明；用户请求原因解释时，仍按证据回答或限定未知。该行为由System Prompt Response Policy拥有，不在工具描述重复设置。
