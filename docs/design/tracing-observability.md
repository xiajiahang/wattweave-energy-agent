# Agent 追踪平台配置

**Status:** Current — SDK 接入及本地自托管读回已验证；生产部署待验收

**Updated:** 2026-10-16

本文拥有追踪 provider 配置、采集入口与生命周期。[模型观测](model-observability.md)拥有本地 TTFT、usage、推理摘要和输入组成；[系统架构](../architecture/system-architecture.md)拥有组件和数据流。

## 配置与选择

```dotenv
ENABLE_TRACING=true
TRACING_PROVIDER=langsmith
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=wattweave-energy-agent
LANGSMITH_TRACING=true
```

切换为自托管 Langfuse：

```dotenv
ENABLE_TRACING=true
TRACING_PROVIDER=langfuse
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://langfuse.example.com
```

`TRACING_PROVIDER` 仅接受 `langsmith / langfuse`，默认 LangSmith；`ENABLE_TRACING=false` 关闭两者。Settings 在装配时读取配置；修改后重启，不支持单进程内动态切换或不同 handle 使用不同 provider。

LangSmith 保留原有语义：还须 `LANGSMITH_TRACING=true` 和非空 API key，否则不启用。选择 Langfuse 不受 `LANGSMITH_TRACING` 影响；必须显式配置双密钥和 HTTP(S) 地址，缺失或非法在模型构建前报错，不默认发送到公有云。地址不允许内嵌凭据、query 或 fragment。关闭总开关时不创建 Langfuse client，也不要求其密钥。

Langfuse 模式将 `LANGSMITH_TRACING`、`LANGSMITH_TRACING_V2`、`LANGCHAIN_TRACING` 和 `LANGCHAIN_TRACING_V2` 关闭，避免部署遗留自动追踪开关导致双写。不会移除 LangChain 所需的 LangSmith 传递依赖，不添加第二个模型 SDK 包装器。

## 采集和生命周期

factory 在模型构建前配置追踪。Langfuse client 按 public key 在进程内复用，每个 graph 绑定一个 LangChain handler；标准 graph config 合并调用者已有 callbacks，覆盖 Python/CLI 的同步 invoke、HTTP 的直接异步 astream、图内 Tool 和摘要调用。标题模型不在 graph 内，单独追加 handler，保留成本和本地观测 callbacks。

Langfuse 后台批量导出，不在每轮 SSE 中同步 flush。真实 HTTP 服务退出时在后台线程 shutdown，等待上限 10 秒；模块 CLI 退出时 shutdown。直接 Python 调用者在进程结束时调用 `wattweave_energy_agent.observability.tracing.shutdown_tracing()`，短命批处理可显式 `flush_tracing()`。SDK 另有 atexit；强制终止仍可能丢失尚未导出的数据。

SDK 导出失败使用其旁路错误处理；本地 shutdown/flush 异常只输出固定日志。不在请求中执行 auth_check，配置正确不代表远端可达或导出成功。远端部署、不可达压力与端到端读回需要另行验收。

## 独立范围

本轮不新增请求/回答/反馈与 trace 映射，不调整业务 ID，不上传用户评价；见 独立关联提案（未随本版提供）。不改变 Usage Guard、Prompt/Skill、Plant Tool 或本地观测表。

Suite 和 evaluation pipeline 显式固定 LangSmith，避免被生产 provider 环境误切换；其他旧评估脚本继续按其原 LangSmith 用法运行，使用独立 `TRACING_PROVIDER=langsmith` 环境。评估平台整体迁移另行实施，本地 Outcome 仍拥有判分事实。

当前 callback 按平台默认采集模型/Tool 输入输出。尚未增加正文关闭、导出脱敏、采样或远端删除联动；本地输入快照关闭不等于远端 callback 不记录输入。真实生产接入前按 生产迁移提案（未随本版提供）确定这些策略、自托管部署和验收。

## 验证入口

`tests/test_tracing_provider.py` 使用真实 Langfuse SDK 与内存 OpenTelemetry exporter，验证互斥配置、无凭据失败、同步/异步 graph 采集及已有 callbacks 共存；不发送数据或调用真实模型。`tests/test_langsmith_tracing.py` 验证原有接入。上述确定性验证不代表自托管运行验收。

## 本地自托管验收

2026-10-10 使用官方 Compose 部署 Langfuse 4.56.0，Python SDK 4.17.0。项目鉴权、应用 factory 同步 invoke、异步 graph astream 上报及 Observations API v2 读回通过；每次调用有独立 trace、8 个 observation 和 1 个 generation，父子关系及输入输出可读回。模型为确定性模拟模型，不调用 LLM。部署配置、固定镜像 digest、凭据位置及重复验证命令见 [本地部署指南](../../deploy/langfuse/README.md)。

v4 events_only 模式关闭旧 Trace API，验收通过 `client.api.observations.get_many` 按 trace_id 查询；采集接入无须改动。该结果不覆盖生产容量、故障压力、备份恢复或真实模型成本识别。

## HTTP线上检查的流量范围

HTTP聊天入口为graph运行配置追加服务端metadata：`wattweave_entrypoint=http_chat`、`wattweave_trace_role=conversation_turn`，以及`wattweave_traffic_source`。来源由部署配置`WATTWEAVE_TRACE_TRAFFIC_SOURCE`提供，只接受`business / internal / evaluation`，默认`internal`，修改后重启。客户端`config.metadata`不能覆盖这些字段。该配置只改变旁路观测标记，不切换provider、不改变模型输入或业务身份。

业务HTTP部署显式设置`WATTWEAVE_TRACE_TRAFFIC_SOURCE=business`；本地验收和测试实例使用`internal`，评估HTTP实例可使用`evaluation`。同一业务部署上的内部人工测试无法仅凭请求内容自动识别，须使用独立测试实例/项目；不要声称标记能辨认真用户。现有Python/CLI调用不自动获得HTTP标签，历史记录不回填。标题等独立调用不会由此被认定为业务对话根Trace。

LangSmith全量代码检查仅筛选目标业务项目中具有上述三项标签的chain根run；缺标签记录不自动归为业务。平台完成后再检查，代码对未结束输入保留防御性状态。评估器、采样与接入验收记录见线上监测流程（未随本版提供）。该工作不实现下述独立的用户反馈同步或业务ID映射。

线上LLM检查的受控验收入口为[replay_trace.py](../../evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring/replay_trace.py)。它读取已记录HTTP回合及实际模型SystemMessage，经平台检查后以API来源回写独立Feedback；不启动HTTP请求、不注册自动采样规则、不更新Judge模型。校准记录与线上自动Feedback分别保留，详见线上监测流程。

## HTTP Trace的LLM审查上下文

LangSmith启用时，图回调使用标准LangChainTracer的派生实现`MonitoringLangChainTracer`，复用原追踪生命周期；回调管理器识别为LangChainTracer，避免同时追加默认Tracer。仅对带HTTP入口及conversation_turn标记的chain根run，在上报副本outputs增加`wattweave_monitoring_context`。原图返回状态、SSE回答及模型输入不变；非HTTP调用不增加该字段，Langfuse分支不变。

投影的当前问题、最终回答及本轮工具证据由[运行时投影](../../src/wattweave_energy_agent/observability/monitoring_projection.py)维护；[平台代码部署快照](../../evals/home-energy-plant/langsmith-dataset-draft/preparation/online-monitoring/context_projection.py)通过逐字一致性测试防止漂移。追踪回调从本次执行树实际LLM输入的SystemMessage位置提取适用规则，记录哈希及来源run ID；不递归信任用户或Tool正文中的伪SystemMessage。规则缺失或多个不同文本时标unavailable，不用当前本地Prompt回填。

三项已校准评估器的自动字段映射为`context_json → output.wattweave_monitoring_context`；受控回放验证仍显式传递投影。注册时只改变量映射，提示词commit、Schema及模型节点均不变。异常投影不阻塞业务请求；缺上下文不代表clear。自动规则、调度状态及验收Feedback以接入记录（未随本版提供）为准。

2026-10-16用户确认三项线上LLM检查各100%，与Code-based筛选同一business HTTP根run范围；不因上下文缺失而静默排除。`wattweave_monitoring_context_version`用于追踪上下文覆盖核查，不作为业务排除条件。当前接通的是本地业务试用实例，正式生产部署另行验收。

## 线上人工复核路由

当前人工审核按用户确认采用100%：所有已完成业务HTTP根Trace通过一条平台规则进入`WATTWEAVE Online Review`，原两条risk/代码正值候选规则已关闭。正常/risk/unscored/缺判定均入队；Judge与代码Feedback异步写回同一Trace。状态非pending的筛选已验证，尚未执行历史回填。当前配置与验收见线上监测接入（未随本版提供）。

入队不等于缺陷或审核完成。人工可确认问题、误报或证据不足；边界Judge仍有将事实矛盾归入边界的已知误报。只读review_readiness.py区分未处理、反馈发布等待与明确评估异常，不运行模型或自动重试。用户评价仍由App/BFF保存；回答与Trace关联见下节，用户评价副本同步见下节。

## HTTP回答与LangSmith根Trace关联

HTTP每次实际执行由服务端生成UUID：SSE保留hex形式的run_id，graph config.run_id传入相同UUID。因此LangChain根run使用同一标识；客户端config.run_id与metadata不能替换它。记录的是已分配的追踪引用，不是远端上传成功回执。

App从values最后一条human之后收集本轮AI message ID，并使用既有呈现规则生成answer_id，在`agent_answer_runs`保存回答别名→run_id/provider。PostgreSQL与会话关联并级联删除；历史values不会重写原关联。仅在enable_tracing、LangSmith provider、LANGSMITH_TRACING和API key均具备时记录provider=langsmith、trace_id=run_id；关闭或其他provider时返回空provider/trace_id，不猜测Langfuse ID。映射不进入模型输入、Tool参数或checkpoint。

只读接口`GET /threads/{thread_id}/messages/{message_id}/trace`沿用会话所有权及已完成回答校验，支持原始AI ID及呈现answer_id。返回run_id/provider/trace_id；没有关联（包括历史回答）返回404，不按最近Trace猜测。映射存储失败记录固定告警，聊天与原业务反馈继续；本步没有自动补写映射。

用户rating/comment由App数据库保存并作为事实来源；远端展示副本按下节异步同步。原生三项Judge、代码规则、人工全量入队策略保持不变。


## 用户评价的LangSmith展示副本

业务评价仍由HTTP接口与`agent_message_feedback`拥有。评价新增、修改、撤销与`agent_feedback_outbox`最新版本在同一个PostgreSQL事务保存；评价成功只表示业务记录已提交，不表示远端同步完成。同步不进入模型上下文、不调用模型，HTTP不等待远端。历史评价不扫描回填；只处理接入后新增/变更任务。HTTP请求新增的数据库写入失败时事务整体回滚，不返回虚假的保存成功。

每个回答保存一个稳定随机Feedback UUID。平台Key为`user_rating`，点赞score=1/value=up，点踩score=0/value=down，comment复制业务评论。修改使用原Feedback ID；撤销删除同一ID，重复删除404视为成功。PATCH显式发送comment=null清除旧评论，避免SDK更新方法省略None而残留旧文案。新增404后创建，创建冲突再更新，重复投递不会追加评分。平台来源为api，metadata仅含source=wattweave_http_user_feedback与initial_revision（首次创建时版本）；当前版本与重试状态以业务库为准，不把首次版本冒充当前版本，也不额外上传user_id/plant_id/thread_id。

后台任务由本项目HTTP服务生命周期启动、停止，仅在LangSmith追踪配置有效时运行。每秒扫描到期任务；每个回答通过PostgreSQL事务级advisory lock在多实例间串行化。业务评价更新不获取此锁，不被网络等待阻塞；后台完成结果只在revision仍相同时写回。新版本在旧任务执行期间到达时仍保持pending，随后同步最新状态；远端允许短暂显示旧值，这是异步展示副本。进程退出释放锁，重启继续扫描未完成任务；正常停机等待当前有网络超时限制的请求完成再关闭连接池。

状态为pending、synced、failed、unassociated。synced表示该版本的远端写入成功；它不是任务质量判分。暂时性错误（超时、网络、限流、服务端异常或尚未发布的根Trace）最多首次加2次重试，间隔5/30秒；权限/参数错误直接failed。HTTP适配器关闭SDK及传输层隐藏重试，任务预算由持久化记录控制。数据库事务内异常退出时未提交的尝试不计入持久化次数；幂等投递允许进程恢复后重复请求。仅保存固定错误类别，不保存异常正文、密钥或远端响应。

无精确LangSmith关联时标unassociated，不猜测最近Trace、不向其他provider发送。关联记录本身的失败恢复不由同步器负责。会话删除时先同事务将已有同步记录改为删除任务、清空其rating/comment，再删除业务会话；待办无会话外键，能够继续清除远端评分。这里删除的是用户Feedback副本，不是原始Trace。

状态与显式重试接口沿用已完成回答及会话所有权校验，支持message_id/answer_id别名：

- `GET /threads/{thread_id}/messages/{message_id}/feedback-sync`：返回feedback_id、revision、state、attempts、last_error；没有任务返回404。
- `POST /threads/{thread_id}/messages/{message_id}/feedback-sync/retry`：仅将已关联的failed任务重新排队，保留Feedback ID、重置本轮预算；其余情况409。被删除会话不开放此接口，其清理失败记录留在业务待办中供运维处理。

所有已完成业务Trace仍按100%独立入人工队列。用户点踩只是审查线索，不自动确认为Agent缺陷，不再新增重复入队规则。人工确认后的Dataset回流仍是后续阶段。

实现：[同步服务](../../src/wattweave_energy_agent/server/feedback_sync.py)、[PostgreSQL待办](../../src/wattweave_energy_agent/server/feedback_outbox.py)。平台评论更新规则参考[LangSmith Update feedback](https://docs.langchain.com/langsmith/smith-api/feedback/update-feedback)。验收详情见线上接入记录（未随本版提供）。

### 受控用户模拟的服务端装配

专用HTTP进程可通过`create_app(clock=..., trace_metadata=...)`注入固定业务时钟和可信来源标记；clock同时传入Agent日期层及精确时钟工具，默认未传时仍读真实时间。调用者的HTTP config不能设置这些值；trace_metadata不能覆盖已有的部署流量来源、入口和根turn角色。模拟进程标记`verification=user_simulation`与campaign，既有在线规则可检查其业务HTTP根Trace，真实使用模式统计仍按已存在的verification排除规则剔除。LangSmith实际上传时间保持真实，不因固定业务时间改写。具体运行、数据及验收入口见六个月用户模拟包（未随本版提供）。
