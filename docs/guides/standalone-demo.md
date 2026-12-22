# 独立运行 WattWeave

需要 Docker Engine 和 Docker Compose v2。首次构建会下载 Python、Node 和锁定的依赖。命令从项目根目录运行，浏览器访问 [本地聊天](http://127.0.0.1:8080/)。

| WATTWEAVE_MODE | 模型与工具 | 数据与会话 |
|---|---|---|
| mock（默认） | 脚本固定回复，不请求模型 | 内存，可测试界面、流式输出和历史 |
| demo | 自选模型、真实 Deep Agents 和内置 MCP | 合成家庭数据，重启丢失会话 |
| production | 外部模型与外部 MCP | 需要另配 PostgreSQL、Redis 和可信身份 |

## 使用自己的模型

在仓库根目录创建本地 `.env`，已有文件请只修改下列字段。不要提交密钥。

```dotenv
WATTWEAVE_MODE=demo
MODEL_NAME=your-model
OPENAI_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=replace-with-your-own-key
```

替换示例地址、模型名和密钥。模型需要支持 OpenAI 兼容 Chat Completions、流式工具调用、temperature 和 max_completion_tokens。如果模型网关运行在 Docker Desktop 宿主机，请使用 `http://host.docker.internal:端口/v1`。容器内 127.0.0.1 指向容器自身。

```bash
docker compose up -d --build --wait
docker compose ps
curl -f http://127.0.0.1:8080/api/info
```

界面显示“合成数据”后可提问。信息接口仅检查服务启动，第一次对话才验证模型配置。问题、上下文和工具结果会发送到所配置的模型提供商，可能产生费用。Demo 使用内存计数和示例费率，不能替代提供商的账单或消费上限。请勿输入真实用户信息。

## 用已知结果验收

| 问题 | 可以核对的事实 |
|---|---|
| 家里光伏和电池的装机容量是多少？ | 光伏 5 kW，电池 10 kWh |
| 昨天家里用电多少？各来源分别是多少？ | 共 26 kWh，光伏直供 10、电池 6、电网 10 |
| 昨天 13 点为什么没有充电？ | 电池已到 80% 充电上限 |
| 昨天 23 点为什么从电网买电？ | 电池到达 20% 下限，家庭负载 1 kW |
| 分析过去七个完整自然日的发电和上网变化 | 光伏每日 20 至 26 kWh，周一最低，周日最高 |

模型自行决定如何使用工具。诊断只描述这个合成家庭。发电、负载、充放电按上海时间变化，电池忽略损耗。购电和上网单价分别为 0.6 和 0.3 元/kWh。周一、三、五晚 22 点记录放电下限示例事件。

- 时间范围左闭右开，不提供未来数据。时间序列与诊断区间最多 7 天，事件 31 天，统计 366 天。时间序列全量汇总，明细最多 96 点。
- 统计支持能量、购售电金额、净成本、周期对比、按日和按时间分桶、能量构成。最多 192 个桶。对比与分桶请分开查询。
- 无气象基线、真实设备故障或动态电价。暂不提供节省金额、收益率、跨日同时间段分组或定价分析。白天光伏偏低且缺乏有效基线时返回证据不足。
- 内置服务只接受 `plant_demo`，七个工具均为只读，使用与外部服务相同的 [v9 契约](../../shared/home-energy/assets/tool-schemas.json)。

## 切换与排障

```bash
docker compose logs --tail 80 chat
WATTWEAVE_MODE=mock docker compose up -d --wait
docker compose down
```

默认只监听本机。端口冲突时在 .env 中设置 WATTWEAVE_PORT 并相应修改浏览器地址。更换模式后请刷新页面，必要时新建会话。更新源码后重新加 --build。

production 沿用 [本地联调指南](local-development.md) 的外部服务配置。需额外提供容器可达的 WATTWEAVE_AGENT_USAGE_REDIS_URL、WATTWEAVE_AGENT_DATABASE_URL、WATTWEAVE_PLANT_MCP_ENDPOINT、已注册定价的模型以及与工具服务一致的 WATTWEAVE_AGENT_PLANT_REGISTRY。该模式不启动内置 MCP。Compose 自带的 PostgreSQL 可用 `docker compose up -d postgres` 单独启动，容器间使用 postgres 主机名。内置聊天页使用开发令牌，production 仅用于本机外部服务联调。接入真实用户前必须替换开发身份和浏览器令牌，配置鉴权网关及数据访问控制。不要将本地端口暴露到公网。

## 无模型密钥的完整链路测试

按 [开发指南](../../CONTRIBUTING.md) 安装前端依赖和 Chromium 后运行 `bash tests/demo_smoke.sh`。脚本在独立 Compose 项目内用本地协议桩指定调用顺序，验证浏览器、主 Agent、分析子 Agent、Skill 读取、MCP 工具和流式回复，结束后清理测试容器。默认测试端口为 18080，可用 TEST_CHAT_PORT 修改。这项测试不评价模型推理质量。
