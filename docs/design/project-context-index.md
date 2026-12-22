# WattWeave Energy Agent 项目上下文索引

**Status:** Current

独立体验入口见[独立 Demo 指南](../guides/standalone-demo.md)。Compose 通过 `scripts/demo/app.py` 装配三种聊天模式。以下三个仓库用于完整外部联调。

**Updated:** 2026-10-17

## 1. 使用方式

本文是跨仓库事实和资产导航，不重复架构、Agent 行为或机器契约。第一次进入项目时按以下顺序阅读：

1. [README](../../README.md)：项目定位、运行和常用验证；
2. [AGENTS.md](../../AGENTS.md)：Coding Agent 工作规则；
3. [系统架构](../architecture/system-architecture.md)：系统、仓库、信任和数据流边界；
4. [Agent 设计](agent-design.md)：Agent 上下文、规划、Skill、Tool 和回答机制；
5. [PRD](../requirements/home-energy-agent-prd.md)：产品目标、用户能力和验收要求。

发生冲突时，不用历史计划决定当前行为。以当前代码、机器契约、运行时资产、确定性测试和上述权威文档为依据；无法确定时先停止并对齐。

## 2. 三个仓库

```text
wattweave-plant-data-generator
  scenarios + validators + independent Oracles
                    │
                    │ Tool-ready fixture documents
                    ▼
wattweave-plant-tool-service
  read-only MCP Tools + deterministic diagnosis
                    │
                    │ contract-valid MCP results
                    ▼
wattweave-energy-agent
  conversation + Skill + Prompt + planning + explanation
                    │
                    ▼
                WATTWEAVE user
```

| 仓库 | 当前职责 |
|---|---|
| `wattweave-energy-agent` | 对话运行时、规范 Plant/UI Contract、Prompt/Skill、Adapter、聊天前端和评估 |
| `wattweave-plant-tool-service` | 七个只读 MCP Tool、契约校验和确定性诊断 |
| `wattweave-plant-data-generator` | 场景、Fixture、校验器、独立 Oracle 和完整粒度联调数据 |

当前开发版本已完成实现，尚未冻结为发布 tag。三仓 commit、未提交边界及验证证据统一见
2026-10-07 开发检查点（未随本版提供）。

## 3. 当前兼容版本

| Asset | Version | 权威来源 |
|---|---:|---|
| System Prompt / knowledge index | `4.3.0` | [system-prompt.md](../../agents/home-energy-agent/system-prompt.md) |
| System Prompt 审查副本 | `4.3.0` | [当前副本](../../agents/home-energy-agent/system-prompt-v4.3.0.md)；历史版本见 [Prompt changelog](../../agents/home-energy-agent/CHANGELOG.md) |
| Summary Prompt | `1.0.0` | [summary-prompt.md](../../agents/home-energy-agent/summary-prompt.md) |
| Analysis Skill | `home-energy-analysis@1.0.6` | [SKILL.md](../../skills/home-energy-analysis/SKILL.md) |
| Advice Skill | `home-energy-advice@1.0.3` | [SKILL.md](../../skills/home-energy-advice/SKILL.md) |
| Shared Plant references | `15.3.0` | [治理记录](../skill-governance/home-energy-plant/CHANGELOG.md) |
| Plant Tool Contract | `9.0.0`（已实施） | [tool-schemas.json](../../shared/home-energy/assets/tool-schemas.json) |
| UI Presentation Contract | `1.1.0`（独立于 Plant；确定性链路通过） | [presentation-schemas.json](../../shared/home-energy/assets/presentation-schemas.json)；前端类型由 [生成脚本](../../scripts/generate_presentation_types.py) 派生 |
| Diagnosis evaluation dataset | `1.0.0` | diagnosis smoke review（未随本版提供） |
| WATTWEAVE Eval Suite protocol | `1.0.0`（工程验证通过，模型质量待验收） | [使用说明与 schema 入口](../../evals/home-energy-plant/suite/README.md) |

版本从当前运行时资产和机器契约核对；模型质量、正式身份接入和生产数据接入分别验收。
旧版本与历史验证可从 整理前上下文快照（未随本版提供）追溯。

## 4. 权威资产地图

### 4.1 产品和设计

| 问题 | 当前权威资产 |
|---|---|
| 移动端聊天界面、组件接入与预览入口（含 `/?presentation-preview=1` 实际图表预览） | [移动端聊天 UI](mobile-chat-ui.md) |
| 图表刻度、配色和信息排布实施记录（`/?chart-design=1` 为静态样例，`/?presentation-preview=1` 为正式组件） | 视觉细节提案（未随本版提供） |
| UI 呈现工具的数据引用、布局与历史语义（已实施，确定性验证通过） | [基于结果引用的呈现工具 ADR](../architecture/decisions/2026-10-04-reference-based-presentation-tools.md) |
| 两类 UI 呈现工具的参数、组件、事件与历史接口（已实施） | [当前规格](ui-presentation-tools.md)、设计与实施记录（未随本版提供） |
| 呈现卡片加载体验：稳定外壳、骨架与工具执行进度（已实施，用户验收通过） | 加载体验优化方案（未随本版提供） |
| 产品解决什么、支持什么 | [PRD](../requirements/home-energy-agent-prd.md) |
| 系统由什么组成、模块如何交互 | [系统架构](../architecture/system-architecture.md) |
| Agent 如何理解、规划、调用 Tool 和回答 | [Agent 设计](agent-design.md) |
| 免费 Agent 的使用限制与多模型成本保护（模拟 App HTTP 已接入） | [使用限制与成本控制设计](home-energy-agent-usage-cost-control.md)、实施记录（未随本版提供） |
| 会话安全、PostgreSQL 持久化、自动标题与回复评价 | [系统架构](../architecture/system-architecture.md)、[本地运行指南](../guides/local-development.md)；原方案见 实施记录（未随本版提供） |
| 会话标题两阶段生成（已实施） | 临时标题、后台升级与有限恢复方案（未随本版提供） |
| 会话文件的存储介质、能力图示、隔离与只读权限（已实现，模型效果待验收） | [ASCII 图示与能力表](../architecture/decisions/2026-10-01-conversation-artifact-storage.md#文件系统介质与能力图示)、[完整决策](../architecture/decisions/2026-10-01-conversation-artifact-storage.md) |
| 工具结果卸载与消息摘要显式配置（已实施，模型效果待验收） | [参数、ASCII 流程及专属摘要提示词](../architecture/decisions/2026-10-03-context-compaction-configuration.md) |
| LangSmith/Langfuse 追踪配置与调用入口 | [追踪平台规格](tracing-observability.md)；平台迁移提案（未随本版提供）与独立业务关联提案（未随本版提供） |
| HTTP Trace线上审查上下文及LangSmith自动评估接入 | [追踪规格](tracing-observability.md#http-trace的llm审查上下文)、[运行时投影](../../src/wattweave_energy_agent/observability/monitoring_projection.py)、阶段验收（未随本版提供） |
| 模型推理摘要、TTFT 与输入 token 组成采集（HTTP 已实施，真实网关待验收） | [配置、采集口径、存储及调试展示规格](model-observability.md) |
| Usage Guard 单实例重启后的请求恢复（已实施，旧格式不恢复） | [迭代决策](../architecture/decisions/2026-10-01-usage-guard-restart-recovery.md) |
| 长周期家庭电站联调数据、完整粒度刷新与四段对话 | 长周期端到端场景（未随本版提供）；Data Generator 的 `scripts/build_long_running_demo.py` 为基础生成入口；`scripts/refresh_full_granularity_demo.py` 为完整分钟粒度刷新入口 |
| 两区间时间桶对比、分时组成及 15 分钟动态电价（已实施，确定性验证通过） | [当前能力规格](plant-tool-capability-architecture.md)、[当前 UI 规格](ui-presentation-tools.md)；设计过程见 原提案（未随本版提供） |
| 七个领域工具如何分工及各自核心设计点 | [Plant 工具能力架构](plant-tool-capability-architecture.md) |
| 时序有符号功率与区间电量组成（已实施） | [当前能力规格](plant-tool-capability-architecture.md)；接口演进记录（未随本版提供） |
| 交互浏览领域工具设计、输入输出与示例 | [离线 HTML 指南](../guides/plant-tools.html)；[生成与维护](../guides/plant-tools/README.md) |
| 本轮评估研究的阶段流程、案例建设与 LangSmith 分工（方向已确认，详细方案待讨论） | 评估研究阶段流程（未随本版提供）；早期背景见 评估体系架构设计稿（未随本版提供） |
| 本轮评估的业务分类、备电隔离、目标导向案例与判定原则（已确认，首批案例待验收） | 业务场景与案例设计（未随本版提供） |
| 本轮 Full-turn 逐例验收（首批草稿已编写，证据现场与变体待补） | 案例审核目录（未随本版提供） |
| 分析Skill 1.0.6已审核基线与平台定向回归（专项通过，全量数据准备中） | 平台回归记录（未随本版提供） |
| 本轮 LangSmith Dataset 草稿快照与远程导入记录 | Example 导入包（未随本版提供）；具体状态与平台地址见包内 manifest |
| 后续 46 条案例的前置数据、模式兼容与独立核验（45 条基本证据通过，D05 天气／光照原因目标已确认，区间归因能力及证据待补齐） | 前置数据核验与逐例事实（未随本版提供）；逐例环境索引（未随本版提供） |
| LangSmith 原生 full-turn 实验入口（46 例就绪，D05 阻塞，Judge 待校准） | [通用 Target](../../src/wattweave_energy_agent/evaluation/langsmith_full_turn.py)；使用与验证（未随本版提供） |
| D07 正向数据与回答说明（合成示例，非正式现场） | D07 说明（未随本版提供） |
| Eval Suite 的统一工作流、模型迭代与多轮/快照续测（第一版已实现，模型效果待验收） | 当前入口：[使用说明](../../evals/home-energy-plant/suite/README.md)、实施与验证记录（未随本版提供）、验收清单（未随本版提供）；真实小批预验（未随本版提供）已完成，正式质量基线待审核；当前 thread 隔离复验包与 LangSmith Trace（未随本版提供）已提供；旧批（未随本版提供）保留平台分组问题记录；设计来源：自动化工作流（未随本版提供）及其五阶段文档 |
| 交互浏览 Eval Suite 五阶段、执行模式、Trace、安全与回归门禁 | [单文件 HTML 指南](../guides/eval-suite.html)、[维护说明](../guides/eval-suite/README.md) |
| Eval Suite 全过程可视化、核心标准审核编辑与人工评审（首版已实现，本地工程验收；领域标准待审） | [Workbench 使用与协议](eval-workbench.md)、验收记录（未随本版提供）；原设计记录（未随本版提供） |
| 安全 Eval 的覆盖维度、验收方式与迭代缺口（Suite 判分/报告已接入，真实攻击集与模型验收待完成） | 安全评测迭代记录（未随本版提供）、[Suite 当前范围](../../evals/home-energy-plant/suite/README.md) |
| Runtime Skill 如何驱动领域任务、提供核心能力并组织知识 | [Skill 架构设计](home-energy-agent-skill-knowledge-architecture.md) |
| 历史 Plant Tool v6 接口及实施记录 | 接口重设计对齐稿（未随本版提供）、实施计划与检查点（未随本版提供） |
| 固定诊断由代码如何执行 | [诊断 Workflow 规格](../specifications/diagnostics/) |

### 4.2 运行时模型资产

| Asset | 是否进入模型上下文 | 作用 |
|---|---|---|
| [System Prompt](../../agents/home-energy-agent/system-prompt.md) | 是，始终；文件标题和版本号由加载器移除 | 身份、可信边界、范围、执行原则、安全失败和回答政策 |
| Plant-local date and timezone | 是，每个用户 turn 固定 | 解释“今天、昨天、本月”等日历表达；精确钟点按需调用 `get_current_time` |
| [知识索引](../../agents/home-energy-agent/knowledge-index.md) | 常驻，与 System Prompt 固定组合 | 产品资料发现；专项 SOP 按需加载 |
| Analysis / Advice Skills 与共享知识 | 方法索引由 middleware 提供，正文按需读取 | 专项 SOP、六类产品知识与数据解读 |
| Tool descriptions/input schemas | 注册 Tool 时 | 让模型选择能力并提供业务参数 |
| Tool results | 调用后 | 当前 Plant 的规范化证据 |
| 用户消息和可见会话历史 | 是 | 恢复主体、目标、时间和多轮指代 |

### 4.3 模型不可见的运行时信息

`AgentRuntimeContext` 的可信运行时字段：

- `user_id`
- `plant_id`
- Plant `timezone`
- 本轮冻结的 `turn_date`
- 服务端验证的 `conversation_id`（会话文件隔离；CLI 交互显式提供）

Runtime 使用身份字段做会话隔离和 Plant identity 注入；身份不进入模型。可信时区和本轮日期进入日期层，用户文本不能替换这些值。

### 4.4 开发资产

开发与评估导航见 [文档目录](../README.md)和 评估总入口（未随本版提供）。
历史批次的结果不能自动成为当前模型质量基线；审核与复测状态由原评估资产拥有。

以下内容用于开发、审查和评估，不属于模型上下文：

- `AGENTS.md`、`README.md` 和 `docs/`；
- Skill、Prompt 和 Judge changelog；
- `tests/` 与 `evals/`；
- 实施计划、历史设计和阶段检查点；
- sibling repository 的源码和 Fixture authoring assets。

不能通过把开发文档加载给模型来解决 Runtime Skill 的信息缺失。

## 5. 契约同步方向

Agent 仓库中的 `shared/home-energy/` 是规范来源：

```text
Agent shared Plant package
  ├── runtime profile ──> Data Generator shared-reference snapshot
  └── machine profile ──> Tool Service / other machine consumers
```

使用 [sync_plant_contracts.py](../../scripts/sync_plant_contracts.py) 同步，不独立编辑消费者副本。同步后必须更新消费者 manifest/hash，并在所属仓库提交 drift test 结果。

本地启动入口见 [运行指南](../guides/local-development.md)。

当前源参数为 `--source-package shared/home-energy`；历史 `--source-skill`
作为兼容别名保留。当前三个仓库的 `tool-schemas.json` 与 `canonical-plant-schema.json` 文件哈希一致；本轮两个消费者 drift 检查均通过，结果见开发检查点；其他工作树改动保留在所属仓库。

runtime profile 复制共享 assets/references；兼容历史源中的 SKILL.md/agents，
但不要求它们存在。它不是完整 Agent Prompt/专项 Skill 发布包。

Tool Contract 版本只在机器接口语义变化时升级。只修改 Skill 说明而不改变 Tool schema 时，Tool Contract 版本保持不变。

## 6. 当前请求执行边界

| 请求类型 | 当前执行所有者 |
|---|---|
| 通用家庭能源知识 | Agent + Runtime Skill |
| 当前 Plant 状态、设置、历史、事件、统计 | Agent 选择最少原子 Tool；Tool Service 返回证据 |
| 五类固定诊断 | Agent 选择类型/时间；`diagnose_plant_behavior` 执行完整确定性流程 |
| 非固定分析 | LIVE_MCP 的分析子 Agent 在平台归一化证据上推理，主 Agent 汇总 |
| 控制请求 | 只读边界；不发送、排队或模拟设备命令 |

详细边界见 [Agent 设计](agent-design.md)。

## 7. 验证入口

### 7.1 Agent repository

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
bash tests/home-energy-plant/validate.sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
```

### 7.2 Tool Service repository

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
```

### 7.3 Data Generator repository

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
```

### 7.4 跨仓库真实 MCP Gate

在 Agent repository 中运行：

```bash
WATTWEAVE_PLANT_DATA_GENERATOR_ROOT=/path/to/wattweave-plant-data-generator \
WATTWEAVE_PLANT_TOOL_SERVICE_ROOT=/path/to/wattweave-plant-tool-service \
.venv/bin/pytest -q \
  tests/test_aggregate_diagnosis_integration.py \
  tests/test_plant_mcp_integration.py
```

这条 Gate 使用真实 Generator、隔离数据库、Streamable HTTP Tool Service 和 Agent Adapter，但不调用 LLM。

本次核验结果见 开发检查点（未随本版提供）；
旧 gate、版本和批次见 历史索引快照（未随本版提供）。

## 8. 评估资产与迭代入口

- 评估总入口（未随本版提供）：数据集与历史批次导航。
- [Suite 当前协议与命令](../../evals/home-energy-plant/suite/README.md)：check/run/grade/report 与回归机制。
- [Eval Workbench](eval-workbench.md)：标准审核、证据浏览与人工裁决。
- 评测问题台账（未随本版提供）：发现、人工裁决、修复与复测证据。
- 数据集生成准则（未随本版提供）：情景、自然提问、Fixture 与 Gold 审核。
- thread 隔离复验包（未随本版提供）：真实小批次证据，不代表全量质量基线。

确定性工程检查与 LLM 质量评估独立。迭代先审核案例、Gold、环境和预期，再显式授权运行模型评测。
历史自动 PASS、未运行、阻塞和人工争议保留原记录，不因开发完成升级为验收通过。

## 9. 当前限制

- 模拟 App 的 FastAPI HTTP/SSE 入口已接入；真实 WATTWEAVE 身份授权尚未实现；
- 真实 IoT 云数据尚未接入当前 Fixture Tool Service；
- Tool Service 当前测试身份边界不是生产多租户协议；
- HTTP/CLI Checkpoint 和过程文件 Store 已使用 PostgreSQL；评估和单元测试内存实例不提供生产持久化；
- 不提供设备控制 Tool；
- 只有五类固定诊断由确定性 Workflow 覆盖；
- KNOWLEDGE 端到端数据集仍需基于当前用户知识层重建并重新评审；
- 归档文档只提供历史追溯，不定义当前架构或运行行为。

## 10. 更新规则

发生以下变化时更新本文：

- 仓库职责或跨仓库同步方向；
- System Prompt、Skill、Tool Contract 或 Dataset 兼容版本；
- 权威资产位置；
- 验证命令或评估入口；
- 当前项目阶段和已知限制。

不要在本文维护详细架构、Agent 流程、Tool 字段或诊断树；链接其唯一所有者。


### HTTP用户评价与观测关联

新回答可通过受鉴权的回答Trace接口定位LangSmith根run；业务评价与持久化待同步任务同事务提交，由HTTP服务后台同步user_rating副本，支持修改、撤销及有限重试。接口、状态和边界由[追踪规格](tracing-observability.md#用户评价的langsmith展示副本)维护；验收记录（未随本版提供）区分合成协议验证与真实业务流量。


### Full-turn在用Dataset

回归候选集46条与改进集D05一条已建立，原草稿保留历史。统一基线及四例重复执行完成，四项原生Judge缺判定待人工，正式baseline-v1尚未验收。Dataset身份、候选版本及现行验收结论由数据集归纳与基线记录（未随本版提供）维护。

### 使用模式探索入口

已接入独立 LangSmith 信息提取器及手动窗口归纳，不依赖付费 Insights；自动提取和批量报告已通过受控验证，人工复核及真实业务发现仍需推进。当前平台身份、命令、输出与限制由自建探索说明（未随本版提供）维护。

### 六个月家庭电站与用户模拟

受控用户模拟使用独立开发用户和Plant、固定业务时钟、真实HTTP/MCP入口；用户心智Skill和任务包仅供外部模拟者使用，不挂载到业务Agent。准备、启动及验收状态由六个月用户模拟包（未随本版提供）维护，数据生成代码位于Data Generator的`scripts/build_user_simulation.py`。


2026-10-18评估状态：最新正式回归基线为baseline-v2（46例，42原生+3补评+1受托审核），原baseline-v1保留。冻结身份、资产指纹、Code校验版本和模型对比约束以基线验收记录（未随本版提供）末节为准。

三模型对比的核心质量图表投影、去重口径与发布入口见实验核心质量图表指标（未随本版提供）。原始 Judge 反馈与数值展示投影分开保存。

### 在线成果指标与批量用户模拟

五项成果指标及成本性能的任务级采集入口见批量模拟与指标包（未随本版提供）。三阶段规模为5家庭/20任务、20家庭/100任务、100家庭/1000任务；实际执行进度与阶段回执以运行目录的`pipeline-status.json`及`gate.json`为准。独立审核提示词继承既有平台Judge模型配置，原Full-turn评估器保持不变。

本轮暂停位置及恢复顺序见在线成果指标检查点（未随本版提供）。
