# WATTWEAVE 家庭能源上下文与 Skill 架构

> 状态：当前已实现；本地结构验证不代表模型效果通过。
> 更新：2026-10-07
> 专项版本：`home-energy-analysis@1.0.6`、`home-energy-advice@1.0.3`
> 共享资料版本：`15.3.0`；开发记录见 [CHANGELOG](../skill-governance/home-energy-plant/CHANGELOG.md)。

## 1. 核心决定

全局行为边界与最小执行约束常驻，产品知识按需读取，专项任务方法通过现有 Skills middleware
发现。LIVE_MCP 主 Agent 发现 Advice Skill，分析子 Agent 按需读取 Analysis Skill。
详细取舍见 [ADR](../architecture/decisions/2026-09-26-domain-context-layers.md)。

```text
一个 System Message
├── System Prompt：身份、信任、范围、最小执行约束、安全失败、回答
├── 知识短索引：六个产品主题 + 数据解读（不加载正文）
└── 当前时间 + 框架按既有机制附加的工具/Skill 索引

按需内容（两个隔离目录，通过 CompositeBackend 挂载）
├── skills/                         默认虚拟根 /
│   ├── home-energy-analysis/SKILL.md   分析任务方法
│   └── home-energy-advice/SKILL.md     家庭决策方法
└── shared/home-energy/             公共资料，虚拟路径 /shared/home-energy/
    ├── references/knowledge/        六份领域知识
    ├── references/runtime/plant-data-contract.md
    └── assets/                     机器契约（内容不变）
```

常驻源文件由 Agent factory 组合；专项索引由现有中间件生成，不能再手写重复目录。
两个 Skill 不是互斥路径：一次任务可不用、只用其中一个或组合使用两个。

## 2. 单一职责与加载边界

| 资产 | 核心职责 | 不包含 |
|---|---|---|
| 基础 System Prompt | 身份、权限、时间、依赖与复用、证据适用性、停止条件、安全、回答 | 通用七步 SOP、产品知识正文、诊断树 |
| knowledge-index.md | 发现产品知识与数据参考 | 资料正文、第二份 Skill 索引 |
| analysis Skill | 选择起始证据、重点、深入问题与分析停止条件 | 简单查询的必经流程、重跑聚合诊断 |
| advice Skill | 目标、可行性、适用证据、选项取舍与条件建议 | 自动调度求解、设备写入 |
| 共享知识 | 稳定机制、关系、误解、权衡和能力边界 | 完整工具 schema、工程维护信息 |
| 数据解读 | 流向状态、代表点、统计口径、事件生命周期、跨源兼容 | 平台内部算法、通用工作循环 |
| Tool 描述与 schema | 能力选择、输入及关键结果语义 | 供家庭用户直接展示的原始协议 |

Claim-first 是复杂专项方法的设计原则，不是每个请求必须执行的全局流程。
旧 operating-guide 已归档且不再加载。多目标可共享证据；后续时间范围依赖事件
结果时必须先确认事件，独立请求才可并行。Todo 仅在复杂协调中按需使用。

## 3. 用户领域知识

六个主题保留在 `shared/home-energy/references/knowledge/`，
从常驻知识目录直接可达，不需要先加载一个 Skill。

| 文件 | 面向用户的核心知识 |
|---|---|
| home-energy-system.md | PV/Load/ESS/Grid 的角色、同时流向、并网与备电边界 |
| app-data-and-metrics.md | 实时点位、周期能源、产品 KPI、时间范围和可用性 |
| battery-capability-and-behavior.md | SOC 截止、能量/功率/权限/请求与实际行为的区别 |
| strategies-and-settings.md | 自发自用、TOU、Dynamic Tariff、Backup 的目标与取舍 |
| bills-and-energy-saving.md | 购电成本、外送收益、自用价值、储能移时、节省基线 |
| safety-and-support.md | 危险优先、告警/恢复/停电、支持入口及不可维修边界 |

一般解释和个性化问题可以使用同一资料。是否查 Plant 取决于回答是否需要家庭事实，
不是由“知识”或“建议”标签决定。单个明确数值无需额外读取知识。

## 4. 专项方法的必要性

分析 Skill 适用于开放式表现回顾、多个指标或事件过程关联；单值、简单汇总、
直接差值、事件列表与聚合诊断已经足够的问题不必读取。
方法是：确定问题 → 起始证据 → 选重点 → 有目的深入 → 有界总结。
不把本期高占比当增长贡献，不把邻近样本当精确事件边界，不为分析强造异常。

建议 Skill 适用于结合本家庭与生活限制选择策略、设置或用电安排。
方法是：目标 → 可行条件 → 决策证据 → 比较选项 → 条件建议。
不从聚合负载识别电器；历史规律不保证未来；具体日期需适用价格；
精确节省需平台基准；不声称已执行修改。

这些是经验方法候选，不是效果保证；后续比较其正确性与效率，而非仅数读取次数。

## 5. 固定诊断与数据解释

五类固定诊断始终直接使用 `diagnose_plant_behavior`，其必要说明已进入实际
LIVE_MCP 注册描述。时点/区间、Low-PV 基准、局部/整段与终止结果不依赖
专项 Skill。决策树仍由 Tool Service 执行；Agent 不用原子查询替代结果。

精简数据参考维护最新契约的解释边界：快照分组时间与非负量/显式方向、
完整/部分/不可用流向、代表点与全源统计、事件生命周期、周期比较和跨工具口径。
不把未返回的内部点位假设为可查询能力。

## 6. 能力保留与治理

六类场景仍覆盖：系统与产品机制、家庭状态与设置、历史与汇总、表现分析、
行为解释、决策支持。安全、澄清、失败、多目标、时间与只读边界横跨这些场景，
不需要另建路由类别。

旧 14 份规则资料的迁移落点与验证记录见
实施记录（未随本版提供）。
删除的运行文件可由优化前 `a8e881f` 恢复，不代表删除用户能力。
旧单目标标签只留在开发评估模式，生产不加载。

Prompt、两个 Skill 与共享资料分别有外置版本记录。旧 `skills/home-energy-plant/`
已整体移出；公共知识、数据解释和机器契约归 `shared/home-energy/`。
专项 SOP 及未来专属 references/assets 由各自 Skill 管理；真正共用的资料
在公共目录单一维护，不复制，也不经由另一个 Skill 私有目录引用。
目前专属方法均在各自 SKILL.md，无需新建空目录。当前七工具接口版本为 `9.0.0`。
同步脚本的 runtime profile 是共享资料快照，不是完整 Agent 上下文发布包。

## 7. 验证与非目标

本地验证检查组合、真正的 Skill 发现、引用可读、开发隔离、工具注册、schema、
测试与权威文档一致性。模型评测另行批准，以相同模型/时间/数据/Judge 比较基线；
不能通过改 Gold、评分器或时间注入来制造收益。

不改模型配置、时钟机制、平台算法、工具 I/O、Fixture、控制权限或持久化。
