# WattWeave

[English](README.md) · **简体中文**

WattWeave 是基于 Deep Agents、LangGraph 和 MCP 构建的家庭能源助手。你可以在对话中查看光伏发电、家庭用电和电池充放电情况，用图表比较不同时间段的用电量与购电费用。

## 项目展示

![家庭能源流向](docs/media/energy-flow.gif)

[<img src="docs/media/interaction.gif" width="380" alt="对话中的电池电量趋势和购电费用对比">](docs/media/interaction.mp4)

## 快速开始

安装 Docker 和 Docker Compose v2，运行以下命令。

```bash
git clone https://github.com/xiajiahang/wattweave-energy-agent.git
cd wattweave-energy-agent
docker compose up -d --build --wait
```

打开 [本地聊天页面](http://127.0.0.1:8080/)。默认的 `mock` 模式无需密钥，使用固定回复演示聊天界面和流式输出。

### 用自己的模型体验能源分析

在仓库根目录的 `.env` 中填写支持工具调用的 OpenAI 兼容模型配置。

```dotenv
WATTWEAVE_MODE=demo
MODEL_NAME=your-model
OPENAI_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=your-api-key
```

运行 `docker compose up -d --wait`，刷新聊天页面。此时 Agent 会调用你配置的模型，通过内置 MCP 服务查询模拟家庭电站的数据。模型调用可能产生费用。

可以先问「我家的光伏装机容量和电池容量分别是多少？」。示例电站的光伏装机容量为 **5 kW**，电池容量为 **10 kWh**。再问「昨天电池电量是怎么变化的？用折线图展示」，查看一天中的充放电过程。

演示会话保存在内存中，服务重启后清空。运行 `docker compose down` 停止服务。

## 工作原理

- [主 Agent](src/wattweave_energy_agent/agent.py) 理解问题、调度工具，并将复杂分析委派给[分析子 Agent](skills/home-energy-analysis/SKILL.md)。
- [MCP 工具](shared/home-energy/assets/tool-schemas.json) 提供电站概况、实时快照、配置、时序数据、事件、统计和诊断。当前公开版可查询配置，不能下发设备控制指令。
- [聊天界面](frontend/) 接收流式回复，在对话中展示文字和交互式图表。

接入外部电站服务时，`production` 模式需要兼容上述工具契约的 MCP 服务、PostgreSQL 和 Redis。当前使用开发身份验证，请勿直接暴露到公网。

[开发与测试](CONTRIBUTING.zh-CN.md) · [Apache-2.0 许可证](LICENSE)
