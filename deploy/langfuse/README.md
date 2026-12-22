# 本地 Langfuse

基于 [Langfuse 官方 Compose](https://github.com/langfuse/langfuse/blob/main/docker-compose.yml)，2026-10-10 下载的原始文件保留为 `upstream-compose.yml`。
实际部署版本为 Langfuse 4.56.0，SDK 4.17.0；`compose.yml` 已固定镜像 digest，详情见 `images.json`。
本地配置沿用六个服务及独立数据卷；只发布 loopback Web 3100、对象存储 9190，移除数据库、Redis、Worker 外部端口。

```bash
docker compose -p wattweave-langfuse -f deploy/langfuse/compose.yml --env-file deploy/langfuse/.env up -d
docker compose -p wattweave-langfuse -f deploy/langfuse/compose.yml --env-file deploy/langfuse/.env ps
PYTHONPATH=. .venv/bin/python deploy/langfuse/verify.py
```

访问 http://localhost:3100 。管理员邮箱为 `admin@wattweave.local`；密码读取本目录 `.env` 的 `LANGFUSE_INIT_USER_PASSWORD`。
`.env` 与 `.env.agent.local` 为本机随机生成的凭据，权限 0600，被 Git 忽略。
Agent 使用 `.env.agent.local` 中的追踪配置；主仓库 `.env` 不自动修改。重启 Agent 才切换 provider。

验证脚本运行应用的实际 factory、同步 invoke 和异步 graph astream，模型为确定性 FakeToolChatModel；使用真实 SDK 向本地服务发送数据，再通过认证 API 读回 trace 和 generation。不会发起 LLM 调用。结果写入 `verification.json`。

```bash
# 停止并保留数据卷
docker compose -p wattweave-langfuse -f deploy/langfuse/compose.yml --env-file deploy/langfuse/.env down
```

本部署用于本地功能验证；生产 HA、备份恢复、容量、安全策略不在本次验证范围内。

2026-10-10 验证通过：健康接口 OK、登录页 HTTP 200、项目鉴权成功、同步/异步各产生独立 trace；每个 trace 有 8 个 observation、1 个 generation，输入输出及父子关系读回成功。v4 events_only 模式使用 Observations API v2，旧 Trace API 返回 404。模拟模型未提供平台识别的 model name，故本次不验收自动价格及成本计算。

Web/Worker 重启后，同两条 trace 的 16 个 observation 仍能读回；数据库及对象存储数据卷保留。此检查不等同于备份恢复验收。
