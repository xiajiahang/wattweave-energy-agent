# 本地运行与联调

**Status:** Current

只体验本地聊天或使用合成数据时请先看[独立 Demo 指南](standalone-demo.md)。以下步骤用于完整外部联调。

**Updated:** 2026-10-16

本指南拥有本地开发操作入口。资产版本见 [项目索引](../design/project-context-index.md)，
服务和存储边界见 [系统架构](../architecture/system-architecture.md)。以下命令从 Agent 仓库根目录执行，
除非明确指定 sibling 仓库；独立 checkout 不应复制到本仓库。

## 配置与依赖

按 [README](../../README.md#安装)安装 Python 依赖，复制 `.env.example` 为 `.env`。
填写模型 endpoint/key、PostgreSQL 连接、Redis URL 和开发身份；真实密钥不进入文档或 Git。
`WATTWEAVE_AGENT_DATABASE_URL` 必须与实际 PostgreSQL 用户、密码、端口和库名一致。
已有 volume 的初始化密码不会因修改 Compose 环境变量而自动更新。

```bash
docker compose up -d postgres
docker compose ps postgres
```

Compose 当前只提供 PostgreSQL。Redis 需单独准备并与 `WATTWEAVE_AGENT_USAGE_REDIS_URL` 对齐。
模型默认 `gpt-6-sol / low`，可配置为已注册费率的 `gpt-6.1-sol`；不要将某次本机配置当作代码默认值。

三服务联调建议：

| 服务 | 开发端口 | 配置 |
|---|---:|---|
| Agent HTTP | 8000 | Vite `/api` 默认代理目标 |
| Plant MCP | 8001 | `.env` 设置 `WATTWEAVE_PLANT_MCP_ENDPOINT=http://127.0.0.1:8001/mcp` |
| Vite | 5173 | 显式指定端口 |
| Eval Workbench | 8010 | 独立本地服务 |

`.env.example` 的 MCP endpoint 默认端口为 8000；同机同时运行 Agent 与 MCP 时须按上表改为 8001。
开启领域工具还须设置 `WATTWEAVE_AGENT_HARNESS_MODE=LIVE_MCP`，并使服务端 Plant registry 与 Fixture 的 Plant ID/时区一致。
registry 是服务端开发身份映射，浏览器不能构造生产可信身份。

## 启动与重启

先按 Tool Service 自身 README 启动只读 MCP 服务，再启动 Agent：

```bash
.venv/bin/python -m uvicorn wattweave_energy_agent.server.app:create_app \
  --factory --host 127.0.0.1 --port 8000
```

另一个终端启动前端：

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173
```

打开 [聊天页](http://127.0.0.1:5173/)。前端 `VITE_DEV_TOKEN` 默认 `dev-token`，须与后端开发 token 对齐；`VITE_API_BASE` 默认 `/api`。
聊天页默认隐藏工具调用、模型观测和开发电站选择器；本地调试时显式设置 `VITE_AGENT_DEBUG=true` 并重启 Vite。后台观测采集配置不受此显示开关影响。
界面验收见
[移动端聊天 UI](../design/mobile-chat-ui.md)。开发身份不是正式 WATTWEAVE 网关接入。
修改 `.env`、Prompt、Skill 或模型装配后，停止对应服务进程并用相同环境重新启动。
确认实际监听端口和日志；单纯刷新页面不重装配后端。进程内临时环境覆盖不会自动写回 `.env`。
普通 `docker compose down` 保留会话 volume。

模型观测默认关闭。启用 summary、TTFT 与输入组成，以及离线 tokenizer 准备，遵循
[模型调用观测规格](../design/model-observability.md)。摘要是模型公开概要，TTFT 是客户端首有效 chunk 等待；
这些数据与工具延迟、浏览器绘制时间分别分析。

本地验收使用`WATTWEAVE_TRACE_TRAFFIC_SOURCE=internal`（默认值）。业务HTTP部署使用`business`，独立评估HTTP实例使用`evaluation`。该配置只提供可信观测来源标记，不自动切换追踪provider，也不自动启用平台规则。完整字段及平台筛选边界见[追踪平台规格](../design/tracing-observability.md#http线上检查的流量范围)。

## 完整粒度 Fixture

Data Generator 拥有 `scripts/build_long_running_demo.py` 与 `scripts/refresh_full_granularity_demo.py`。
在显式 sibling checkout 中执行，不使用 Agent 的 `projects/` 或 Generator 保留的 `plant-data.sqlite3`：

```bash
cd /path/to/wattweave-plant-data-generator
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/refresh_full_granularity_demo.py \
  --db /path/to/test-fixtures.db \
  --out /path/to/test-scenario.yaml \
  --plant-id plant-long-running-home-e2e \
  --interval 300
```

DB 必须是专用测试库。MCP 进程设置 `WATTWEAVE_PLANT_DB_PATH` 指向该文件，Plant registry 使用相同身份。
`--interval 0` 为单次生成；循环参数是每次完整生成后的等待，生成本身另耗时。
历史从 2026-07-01 延伸至刷新时间，功率/SOC 原五分钟模拟样本保持值细化至分钟；
统计可验证 1/5/15 分钟、小时、日、区间汇总、比较和组成，受 Tool 跨度/桶预算约束。
价格为历史至明天的十五分钟模拟发布值；金额按固定测试费率核算，与动态价格曲线分别验证。
此夹具不代表真实分钟采样或全部产品指标都有值。
场景、事件、13 项真实 MCP 查询记录和数据局限见 长周期联调记录（未随本版提供）。

## 验证与评估

Agent、消费者 drift 及跨仓 gate 见 [项目索引](../design/project-context-index.md#7-验证入口)。
前端独立执行 `npm test` 和 `npm run build`；图表预览、类型与指南派生文件遵循其维护入口。
确定性检查不调用 LLM；真实模型评估先审核案例/Gold，再按 [Suite](../../evals/home-energy-plant/suite/README.md)显式执行。
Workbench 启动、历史产物导入与审核流程见 [当前规格](../design/eval-workbench.md)。

## 追踪平台切换

设置 `TRACING_PROVIDER=langsmith` 或 `langfuse`，保留 `ENABLE_TRACING` 总开关，修改后重启服务。Langfuse 模式须配置 `LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY`、`LANGFUSE_BASE_URL`。默认仍使用 LangSmith。完整配置和生命周期见 [追踪平台规格](../design/tracing-observability.md)；本地部署与验收入口见 [Langfuse 部署指南](../../deploy/langfuse/README.md)，Eval Suite/pipeline 仍使用 LangSmith。


## 本轮六个月家庭电站人工试用

当前用户试用入口与固定时钟、数据来源、启动方式和观测口径见人工试用准备（未随本版提供）。该启动器在默认8000/5173端口使用独立人工用户、既有六个月合成电站和专用测试数据库，不改.env。MCP使用18001；与普通8001联调入口区分。不是实际设备数据或生产身份接入。
