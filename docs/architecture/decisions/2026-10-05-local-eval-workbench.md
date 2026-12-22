# ADR: 独立本地 Eval Workbench 与追加文件记录

**Status:** Accepted / Implemented

**Date:** 2026-10-05

## Context

Eval Suite 已拥有执行、封存、自动评分、报告和独立人工裁决。领域专家需要审核核心标准、看清对话与证据并持久保存裁决。10 月 2 日的 设计记录（未随本版提供）将运行调度和多人协作留给后续阶段。

## Decision

使用独立 loopback FastAPI 服务和 React 多入口构建。服务读取显式注册的 Suite 目录；新的审核元数据与标准修订写入独立 state-root，以追加文件和 receipt 保存。复用 Suite check、View 与 save_adjudication，生产聊天服务不注册 Workbench 路由。

源编辑在临时目录校验后发布新修订，冻结 plan/Outcome/Grading/Report 保留。四项映射、确认和进度属于 Workbench，自动评分和门禁继续属于 Suite。浏览、保存和确认都不装配或调用 Agent/Judge。

## Alternatives

| 方案 | 取舍 |
|---|---|
| 独立本地服务与追加文件（采用） | 与当前 Suite 权威产物和本地单人流程一致，可持久恢复和审计，复用现有依赖 |
| 扩展生产聊天 API | 生命周期与鉴权耦合，开发资产可能暴露到产品边界，没有首版收益 |
| 静态 HTML 浏览器 | 可以解释和浏览，无法可靠复用本机校验及写入裁决 |
| 新 SQLite/PostgreSQL 元数据数据库 | 有利于多人队列与查询，但增加同步与迁移；首版无需再建文件之外的权威来源 |

## Consequences

单个 state-root 由单进程服务持有。多进程/多人锁、验收门禁接纳人工异议以及跨标准重评仍需单独设计。明确注册、Host/Origin 限制与 session token 限制本地文件操作；这不是公网部署或生产用户身份方案。协议、入口与边界由 [Workbench 当前规格](../../design/eval-workbench.md)拥有。
