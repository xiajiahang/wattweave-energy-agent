# WattWeave Energy Agent

WattWeave 是基于 Deep Agents 的家庭能源对话助手，面向已经登录并绑定当前家庭 Plant 的终端用户。它能解释家庭用电和光伏发电情况，分析能量流向与费用变化，并结合五类确定性诊断给出建议。当前开源版提供七个只读 Plant 工具，可以查询电站配置，尚未开放配置写入。

> [!IMPORTANT]
> 当前项目处于开发与评估阶段。已实现 CLI/Python Agent、LIVE_MCP Adapter、确定性 Fixture Tool 链路及模拟 App 的 HTTP/SSE 聊天入口；真实用户身份授权与 IoT 云数据接入尚未完成。

## 项目展示

### 家庭能源流向

白天，光伏发出的电去了哪里？入夜后，谁在给家庭供电？下面的模拟动画依次展示光伏供电、夜间电池放电和电网充电。

[![光伏、电池、电网与家庭负载之间的能量流向](docs/media/energy-flow.gif)](https://xiajiahang-site.vercel.app/demos/home-energy/index.html)

[切换场景查看交互演示](https://xiajiahang-site.vercel.app/demos/home-energy/index.html) · 房屋由 AI 生成，动画改编自 [Node-RED Energy Overview](https://github.com/pakerfeldt/node-red-dashboard-2-energy-overview)（[Apache-2.0](LICENSE)）。

### 对话中的 UI 组件

用户问“昨天电池电量怎么变化？”，助手用折线图展示充放电过程。追问“上周买电比前一周省钱吗？”，助手用分组柱状图逐日对比购电费用。悬停在图表上可以查看具体数值。

<p align="center">
  <a href="https://xiajiahang-site.vercel.app/demos/ui-tools/interaction.mp4"><img src="docs/media/interaction.gif" width="380" alt="聊天中生成电池电量折线图和两周购电费用对比柱状图"></a>
</p>

[播放完整视频（30 秒）](https://xiajiahang-site.vercel.app/demos/ui-tools/interaction.mp4) · [下载 MP4](docs/media/interaction.mp4) · [阅读项目设计文章](https://xiajiahang-site.vercel.app/projects/home-energy-agent/)

## 一条命令启动聊天

安装 Docker Desktop 或 Docker Engine 与 Compose v2，在项目根目录执行：

```bash
docker compose up -d --build --wait
```

打开 [WattWeave](http://127.0.0.1:8080/)。默认 `mock` 返回固定答案，无需密钥。要体验真实 Agent，请在本地 `.env` 设置 `WATTWEAVE_MODE=demo`、`MODEL_NAME`、`OPENAI_BASE_URL` 和 `LLM_API_KEY`，再执行 `docker compose up -d --wait`。停止服务使用 `docker compose down`。

**[独立 Demo 指南](docs/guides/standalone-demo.md)** 提供配置示例、可核对的问答、数据范围、费用说明及外部服务接入方法。Demo 不需要另外两个业务仓库。

```mermaid
flowchart LR
    UI[聊天页面] --> API[聊天服务]
    API --> Main[Deep Agent]
    Main -->|task| Sub[分析子 Agent]
    Main --> Adapter[MCP 适配器]
    Sub --> Adapter
    Adapter -->|demo| Synthetic[内置只读家庭能源服务]
    Adapter -->|production| External[外部 Plant 服务]
```

## 快速验证

完整检查步骤和外部依赖说明见[开发指南](CONTRIBUTING.md)。

无需模型密钥即可运行以下本地检查。Python 环境使用 uv，前端使用 pnpm。

```bash
uv sync --frozen --extra dev
uv run --frozen --extra dev pytest -q tests/test_agent.py tests/test_dag_todos.py
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
```

## 本地模拟聊天

在两个终端分别运行 `uv run --frozen --extra dev uvicorn scripts.serve_fake:app --host 127.0.0.1 --port 8000` 和 `pnpm --dir frontend dev --host 127.0.0.1`，然后打开 [聊天界面](http://127.0.0.1:5173)。模拟服务使用脚本回复，无需接入电站或付费模型。

## 分发范围

本项目采用 [Apache-2.0](LICENSE)，目前处于发布准备期。未附带内部设计归档、完整评测运行记录、平台注册记录或真实身份配置。评测脚本中的平台标识已替换为示例值，使用前需要自行配置。保留的评测摘要和预检样例仅供参考，不代表当前版本已通过线上评估。使用 `uv run --frozen --extra dev pytest -q -rs` 查看全部测试及跳过原因。模型观测测试的分词资源准备见[模型观测说明](docs/design/model-observability.md)。

## 当前基线

- 一个会话主 Agent，复杂分析通过原生 `task` 委派给家庭能源分析子 Agent。
- `user_id`、`plant_id`、Plant `timezone` 和聊天 `conversation_id` 通过 model-invisible Runtime Context 提供。
- System Message 动态追加本轮冻结的 Plant 本地日期与时区；精确时间按需读取。
- 六个原子证据 Tool 加一个 `diagnose_plant_behavior` 聚合 Tool。
- 五类固定诊断由 Tool Service 中的确定性代码执行。
- Agent 保持只读，不发送、排队或模拟设备控制。

当前兼容版本由 [项目上下文索引](./docs/design/project-context-index.md#3-当前兼容版本)统一维护。

## 核心文档

| 从这里开始 | 内容 |
|---|---|
| [文档导航](./docs/README.md) | 当前规格、运行与验证、历史记录及维护规则 |
| [Project Context Index](./docs/design/project-context-index.md) | 三个仓库、权威资产、兼容版本、验证和下一评估入口 |
| [System Architecture](./docs/architecture/system-architecture.md) | 系统组成、仓库职责、信任边界和数据流 |
| [Agent Design](./docs/design/agent-design.md) | Agent 上下文、目标理解、规划、Skill、Tool 和回答机制 |
| [AGENTS.md](./AGENTS.md) | Coding Agent 工作规则与文档同步要求 |
| [PRD](./docs/requirements/home-energy-agent-prd.md) | 产品目标、用户范围和验收要求 |

## 项目结构

```text
agents/home-energy-agent/       policy/execution constraints + knowledge index
skills/home-energy-analysis/    on-demand analysis method
skills/home-energy-advice/      on-demand decision method
shared/home-energy/       shared references + machine contracts (not a Skill)
src/wattweave_energy_agent/         Agent factory, context, middleware, tools, tracing
evals/home-energy-plant/        versioned evaluation datasets and runners
tests/                          deterministic and cross-repository tests
docs/                           current architecture, design, requirements, history
```

以下为外部依赖的示例目录名。本仓库不包含这些服务或其数据，接入真实数据需要自行提供符合契约的 MCP 服务。

- `wattweave-plant-tool-service`：七个只读 MCP Tool 和确定性聚合诊断；
- `wattweave-plant-data-generator`：测试场景、Tool-ready Fixture、validators 和独立 Oracles。

不要使用本仓库未跟踪的 `projects/` 作为跨仓库集成来源。测试通过显式环境变量连接 sibling checkouts。

## 安装

项目要求 Python 3.11+。

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env
```

在 `.env` 中配置模型 endpoint/key；需要 LangSmith trace 时配置相应 `LANGSMITH_*` 环境变量。

## 本地运行

模拟 App 前端与 HTTP 服务的当前运行说明见[本地运行指南](./docs/guides/local-development.md)。外部服务模式需要 Redis 和 PostgreSQL。Mock 与 Demo 使用内存存储。额度设计见[使用限制与成本控制](./docs/design/home-energy-agent-usage-cost-control.md)。

外部服务联调与生产使用同一 PostgreSQL 17 checkpointer。配置 `.env` 中的
`WATTWEAVE_PG_*` 和 `WATTWEAVE_AGENT_DATABASE_URL` 后启动数据库：

```bash
docker compose up -d postgres
docker compose ps postgres
```

普通 `docker compose down` 保留会话 volume；CLI 交互运行和 production HTTP 服务
均需要数据库连接。会话目录、标题和评价在 App 业务表中；对话 state 由
LangGraph PostgreSQL checkpointer 管理。过程文件由 PostgreSQL Store 按聊天隔离保存；模型只能读取、查找文件，框架产物写入 `/artifacts/`。现有内存会话不迁移。

`DELETE /threads/{thread_id}` 删除本人聊天及相关 Checkpoint、文件和业务数据；运行中返回 409，清理失败返回 503 并保留删除中状态供重试。尚未增加前端删除按钮。

CLI 接受网关等价的 Runtime Context：

```bash
.venv/bin/python -m wattweave_energy_agent.main \
  --runtime-context '{"user_id":"u1","plant_id":"plant_demo","timezone":"Asia/Shanghai","conversation_id":"cli-chat-1"}' \
  "现在家里用电情况怎么样？"
```

CLI 交互必须显式提供可信 `conversation_id`，相同标识恢复同一聊天，不同标识隔离历史和文件。省略用户消息的 wiring check 仍兼容原三字段格式。

### Harness Mode

`WATTWEAVE_AGENT_HARNESS_MODE` 支持：

| Mode | 用途 |
|---|---|
| `ANSWER_ONLY` | 无 Plant Tool 的知识回答 |
| `ROUTING_ONLY` | 暴露单目标理解结果，仅用于评估 |
| `INTERCEPT_FIRST_TOOL_CALL` | 截获首次 Plant Tool 提议 |
| `LIVE_MCP` | 通过 Adapter 执行七个 MCP Tool |

这些 Mode 是运行/评估装配方式，不是用户 Intent Router。完整设计见 [Agent Design](./docs/design/agent-design.md)。

## 验证

Agent repository：

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
bash tests/home-energy-plant/validate.sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
```

真实 MCP 跨仓库 Gate，不调用 LLM：

```bash
WATTWEAVE_PLANT_DATA_GENERATOR_ROOT=/path/to/wattweave-plant-data-generator \
WATTWEAVE_PLANT_TOOL_SERVICE_ROOT=/path/to/wattweave-plant-tool-service \
.venv/bin/pytest -q \
  tests/test_aggregate_diagnosis_integration.py \
  tests/test_plant_mcp_integration.py
```

完整的分仓库命令、兼容 commits 和评估入口见
[Project Context Index](./docs/design/project-context-index.md)。

## 安全边界

- Plant identity 只来自受信 Runtime Context，模型输入中没有 `plantId`；
- Plant Tool 全部只读；
- 聚合诊断结果对其固定现象具有权威性，Agent 不用原子 Tool 重跑原因；
- Tool error、缺失值、unsupported、stale 和数值零不能相互替代；
- 物理风险请求优先执行安全与官方支持边界；
- 当前测试通过不等于 LLM 端到端质量或生产上线已经完成。
