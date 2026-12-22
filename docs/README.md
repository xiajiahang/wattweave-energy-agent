# 项目文档导航

**Status:** Current

**Updated:** 2026-10-07

当前版本已完成开发。本目录按事实所有权组织，开发检查、模型质量验收与生产发布分别记录。
首次进入先读 [项目上下文索引](design/project-context-index.md)，审查本轮交付读
开发检查点（未随本版提供）。

## 当前规格

| 问题 | 唯一维护入口 |
|---|---|
| 产品范围、用户结果、验收条件 | [PRD](requirements/home-energy-agent-prd.md) |
| 仓库职责、信任边界、系统数据流 | [系统架构](architecture/system-architecture.md) |
| Agent 上下文、规划、Prompt/Skill、证据与回答 | [Agent 设计](design/agent-design.md) |
| 运行资产版本、兼容关系、跨仓验证入口 | [项目上下文索引](design/project-context-index.md) |
| 七个 Plant Tool 的能力与语义 | [能力规格](design/plant-tool-capability-architecture.md)；字段以 [规范契约](../shared/home-energy/assets/tool-schemas.json)为准 |
| 专项 Skill 与共享知识分工 | [Skill 架构](design/home-energy-agent-skill-knowledge-architecture.md) |
| 移动聊天、图表、组件与历史回放 | [聊天 UI](design/mobile-chat-ui.md)、[呈现工具](design/ui-presentation-tools.md) |
| 配额与费用限制 | [Usage Guard](design/home-energy-agent-usage-cost-control.md) |
| 摘要、TTFT、token 组成采集 | [模型调用观测](design/model-observability.md) |
| LangSmith/Langfuse 配置切换 | [追踪平台规格](design/tracing-observability.md)；平台迁移（未随本版提供）与独立业务关联（未随本版提供） |
| 评估协议与人工审查 | [Suite README](../evals/home-energy-plant/suite/README.md)、[Workbench](design/eval-workbench.md) |
| 固定诊断的确定性规则 | [诊断规格](specifications/diagnostics/) |

## 运行、审查与历史

- [本地运行指南](guides/local-development.md)：配置、启动、完整粒度 Fixture、重启与验证。
- [Plant 工具指南](guides/plant-tools/README.md)、[Eval Suite 指南](guides/eval-suite/README.md)：导读与生成维护；不是第二份机器契约。
- [ADR](architecture/decisions/)：持久架构决策；已被替代的 ADR 保留 superseded 标识和后继链接。
