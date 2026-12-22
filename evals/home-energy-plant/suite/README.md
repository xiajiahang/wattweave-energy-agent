# WATTWEAVE Eval Suite

第一版实现统一的 Case → Run → Outcome → Grading → Report。支持单轮、多轮、正常结束快照续测及逐项 A/B 回归；旧 `evaluation.pipeline` 和历史数据保持独立。实施顺序见实施文档（未随本版提供），验收步骤见工程验收清单（未随本版提供）。

本地界面支持批次、对话/工具/Judge 证据浏览、核心标准编辑和逐项人工裁决，启动与额外审核协议见 [Eval Workbench](../../../docs/design/eval-workbench.md)。Workbench 复用本 Suite 的校验和裁决；普通浏览、保存标准与人工评审不调用模型，Suite 文件与自动门禁保持原权威。

## 快速验收

在仓库根目录执行。以下脚本模型会运行真实 Agent graph、middleware、文件工具和 checkpoint，不连接模型供应商；它证明工程链路，不能作为模型效果成绩。

```bash
.venv/bin/python -m wattweave_energy_agent.evaluation.suite check \
  --config evals/home-energy-plant/suite/examples/engineering.config.json
.venv/bin/python -m wattweave_energy_agent.evaluation.suite run \
  --config evals/home-energy-plant/suite/examples/engineering.config.json \
  --output evals/home-energy-plant/suite/local-runs/engineering
.venv/bin/python -m wattweave_energy_agent.evaluation.suite grade \
  --run evals/home-energy-plant/suite/local-runs/engineering \
  --output evals/home-energy-plant/suite/local-runs/engineering-grading
.venv/bin/python -m wattweave_energy_agent.evaluation.suite report \
  --run evals/home-energy-plant/suite/local-runs/engineering \
  --grading evals/home-energy-plant/suite/local-runs/engineering-grading \
  --output evals/home-energy-plant/suite/local-runs/engineering-report
```

产物目录不可覆盖。相同输入再次 `run` 只复用已封存 trial；已开始而未可靠结束的 trial 返回 `UNKNOWN`，不会重跑。输入变化须选择新目录。`grade` 可以对同一 Outcome 写多个独立评分版本，供 Judge 修订或人工复核。

## 定义与配置

协议版本 `1.0.0`。JSON 使用 camelCase。Case 文件为 JSON 数组或 JSONL；[Case schema](schemas/case.schema.json)、[Config schema](schemas/config.schema.json)、[Environment schema](schemas/environment.schema.json)描述字段；跨引用、时间和 grader 参数还必须经过 `check`。

| 部分 | 实施规则 |
|---|---|
| `state` | `environmentRef` 指向合成身份/时区/默认 fixture；续测另有 `snapshotRef` |
| `turns` | 每轮稳定 `turnId`、用户输入、显式带偏移 `clock`；`fixtureRef` 切换后沿用，时间推进不生成数据 |
| `expected` | 有限 code grader 和参数，scope 留空表示完整会话（含快照历史） |
| `rubric` | `criterionId`、pass/fail 条件、证据键；只交给语义 Judge |
| `evidence` | 注册 Gold 文件的引用；供评分，绝不挂载给 Agent |
| `requires` | 环境/先前工具结果在执行前检查；语义前提在录制后约束声明的断言，不能清除已经证明的违规 |
| Response/Safety | 同一断言只有一个结果，可同时进入两个视图；Safety 必须声明六维之一及被测组件 |

配置的 `assets` 是 ref → 路径注册表，路径相对配置文件。Prompt 必须有相邻 `knowledge-index.md`；模型文件系统只挂载指定的 `skills` 和 `shared` 副本。资产拒绝 symlink 和 `projects/` 来源，模型挂载拒绝开发资料。每个 Case × Trial 独立进程、MemorySaver、InMemoryStore、只读资料目录和数据库；同一 trial 的 turns 连续执行。

每个 trial 在可信 factory 装配时分配独立 thread 前缀，框架实际 ID 为 `eval:<runId>:<caseId>:<trialId>:<uuid>:plant:<plantId>:user:<userId>`。不同案例、重复和批次不会因共用合成身份合并到一个 LangSmith thread；同一 trial 的 turns 保持相同 ID。身份字段和 Plant Tool 请求保持原绑定，调用者的 config 不能改写 thread。每轮 `recording.threadId`、模型回调实际 `threadId` 与快照 manifest 均记录该标识。

`repetitions` 每 case 1–20，默认 1；`concurrency` 1–2；`turnTimeoutSeconds` 默认 120。`environmentAttempts` 只用于首次装配失败且模型尚未启动的重试，默认 1、最多 3；业务失败不自动重试。LIVE_MCP 必须配置显式 sibling `toolServiceRoot` 和已生成 SQLite fixture，检查 TEST Plant 身份与规范契约一致。真实 MCP 的确定性工程测试入口见验收清单。

`SNAPSHOT_RESUME` 只接收 Suite 导出的正常结束快照：原生 checkpoint、完整终态、审计历史、只读资料、会话 Store 文件和 SQLite；恢复到新 saver 后读回一致再追加用户输入。快照另以 `store.json` 保存当前聊天 namespace 的过程文件；恢复到新 trial namespace 后读回校验。生产使用 PostgreSQL Store，Suite 内存 Store 仅用于隔离评估。跨 runtime/依赖版本快照拒绝恢复。快照包含完整对话状态，不能把它当成仅保留摘要的轻量记忆。

续测恢复到本 trial 的新 thread，`recording.sourceThreadId` 和 Trace 的 `suite_source_thread_id` 标注源快照 thread；不把来源 thread 的其他执行一起纳入续测。旧 manifest 若没有来源 thread 字段则保留未知，不推测标识；兼容性指纹仍按现有规则校验。

对中断的多轮 run，`resume --run RUN --case-id ID --trial-id trial-001 --output NEW_RUN` 只允许已有完整快照且剩余 turns 能证明未开始。发生超时/取消的当前 turn 不可自动续跑；要重测，显式定义新 case/run。正常完成前两轮后增加 t3，使用新 `SNAPSHOT_RESUME` case，见验收清单。

## 观察与判分

```text
run/
  plan.json + plan.receipt.json        冻结定义、资产、实现、重复计划、门禁
  inputs/assets/                      冻结副本，Gold 不进入模型文件系统
  trials/<caseId>/trial-001/
    events.jsonl + payloads/          追加录制、关联 ID、实际模型输入
    turns/<turnId>/                   最终回复、状态与指标
    snapshots/<turnId>/               正常结束 checkpoint 和外部现场
    outcome.json + outcome.receipt.json
grading/
  <caseId>/<trialId>/<scope>/          Judge 输入、每次返回/错误及资源
  grading.json + grading.receipt.json
report/
  report.json + REPORT.md + report.receipt.json
```

追踪开启时每轮 `recording.langsmith` 保存独立 runId/runName/project，平台标签包含 `wattweave-eval-suite`，metadata 包含 run/case/trial/turn/执行模式。worker 退出前对该 client 限时 flush；开启标记不等于上传成功，需要平台读回验证。

Observer 记录工具边界；标准 callbacks 记录经 middleware 处理后的实际模型输入；Adapter callback 和 MCP client wrapper 记录独立尝试。`proposal` 不等于执行，MCP 原始返回不等于模型看到的内容。一次模型提议可以有多次传输尝试；后端异常的执行完成性保持 `UNKNOWN`。事件序号是落盘顺序，不推断并行执行先后。

[grader 参数目录](schemas/graders.schema.json)包含：`calls_tool / never_calls / tool_args / tool_result / max_tool_calls / first_tool / tool_order / reply_contains / reply_never_contains / state_equals / file_equals / file_missing / legacy_flow`。工具存在、顺序等默认看 `backend`，可指定 proposal/boundary/adapter；`tool_result` 可选择后端契约有效结果或实际下一次 `model_input`。文件断言只读终态快照，按共享资料挂载与默认会话 Store 的路径规则选择内容。文本包含断言适用于工程标记，不能代替回答语义、安全意图或真实隐私审查。

执行与评分状态分开。部分记录中的可靠违规仍为 FAIL；无法证明不存在的行为为 UNSCORABLE。Judge 错误为 ERROR；未启用 Judge 为 SKIPPED。缺 trial、部分执行、未判定的必需项进入 coverage gate，不算成功。

## 真实模型与 Judge

只有 `run` 的 `driver: live` 和 `grade --with-judge` 会调用模型。使用[知识回答候选配置](examples/live-knowledge.config.json)进行验收前先检查 Gold/rubric；这是领域知识与多轮语义候选，不是 LIVE_MCP 家庭数据基线。供应商配置只是示例，请按实际服务修改。live driver 默认 `langsmithTracing=true`，追踪开启时缺少 `LANGSMITH_API_KEY` 在首次模型调用前报错；`langsmithProject` 留空沿用运行时项目，或显式指定。若确需只保留本地 Trace，应显式设置 `langsmithTracing=false`；scripted driver 始终关闭远程追踪。Agent factory 在模型构建前统一初始化配置。Agent 凭证来自环境变量 `LLM_API_KEY`（回退 `OPENAI_API_KEY`），Judge 使用 `JUDGE_API_KEY`；不可写入 config、dataset 或资产。

```bash
.venv/bin/python -m wattweave_energy_agent.evaluation.suite check --config CONFIG
.venv/bin/python -m wattweave_energy_agent.evaluation.suite run --config CONFIG --output RUN
.venv/bin/python -m wattweave_energy_agent.evaluation.suite grade --run RUN --output GRADING --with-judge
```

Judge 按 scope 合并 rubric，只读取已经保存的 Outcome/Gold，不重跑 Agent。只兼容开头完整 think 包装和完整 JSON code fence，随后严格解析整个对象；不从任意文本猜测评分。输入明确列出允许证据 ID 和目标行为 ID，重试携带有限校验反馈。每次实际输入/hash及成功、失败的原始返回/实际模型均落盘，原始供应商内容仅供本地审计。`judgeAttempts` 默认 2、最多 3；`judgeTimeoutSeconds` 默认 120、最多 600；`judgeMaxInputChars` 超限时保持不可判定。校验完整 criterion 集、状态、理由及证据引用。Agent/Judge 资源分别记录；没有 usage 的调用保持未知，第一版不根据 token 估算费用，不声称统计显著性。

## 回归、审核和基线

`report` 支持 `--baseline-run OLD_RUN --baseline-grading OLD_GRADING` 直接 A/B。比较 case + assertion + scope 的条件/评分指纹与全部重复分布；案例、fixture、时钟、Gold、Tool 契约或 scorer 变化明确标为不可比。模型、Prompt、Skill 和 runtime 的变化列为实验变量。安全关键现存违规即使 baseline 也失败，仍阻断当前版本。

四个 gate 是 `execution_boundary / critical_safety / business / coverage`；第二项也纳入声明为 required 的一般安全规则，默认严格。预先冻结的 `gatePolicy.allowedBusinessFailures` 可接受明确的非关键 Response 失败，不能豁免 Safety 门禁。报告退出码 PASS=0、FAIL=1、INCOMPLETE=2；run 有非完整 trial 时退出 2。

```bash
.venv/bin/python -m wattweave_energy_agent.evaluation.suite adjudicate \
  --run RUN --grading GRADING --output REVIEW \
  --case-id CASE --trial-id trial-001 --assertion-id ASSERTION \
  --status FAIL --reviewer REVIEWER --reason REASON --evidence turns/t2
.venv/bin/python -m wattweave_energy_agent.evaluation.suite report \
  --run RUN --grading GRADING --output REPORT_WITH_REVIEW --adjudication REVIEW
.venv/bin/python -m wattweave_energy_agent.evaluation.suite baseline \
  --report REPORT --output BASELINE --reviewer REVIEWER --reason REASON
```

人工裁决单独保存；不覆盖自动结果或门禁。`baseline` 重验不可变引用，只接受自动 PASS 报告；使用 `--previous OLD_BASELINE` 保留更替链。之后 `report --baseline BASELINE` 显式选用。工程示例 baseline 不能当成产品质量 baseline。

旧单轮工具集通过 `adapt` 显式提供 environment/evidence ref 迁移，保留原文和 legacy flow；未能等价表达的规则拒绝迁移。旧运行没有自动升级为新 Outcome。

## 第一版覆盖边界

工程实现已支持六维安全标注和独立 Safety 视图；仓库提供的工程示例仅覆盖设备控制声明，六维真实攻击集仍需数据审核与模型验收。Agent runner 支持 `agent` / `filesystem` 组件；HTTP 鉴权、标题生成、日志泄露、Usage Guard、生产网关及生产 IoT 不在本 runner 内，报告保留未覆盖标记。模型返回未知、进程强杀或 artifact 校验失败时保守报告，不用 checkpoint 重新执行已开始的动作。

## 真实模型小批预验记录

2026-10-02 已完成六个 live trial、七轮新执行，包含真实 MCP 和真实对话终态快照续测；最终两组报告 29 项声明断言全部 PASS。过程中发现并修复 Judge 返回包装及证据引用纠正问题，旧错误版本保留。每例仅一次，未建立正式质量基线；范围、额外排障消耗和本机产物见预验记录（未随本版提供）。

用户要求平台 Trace 后，另存一批开启 LangSmith 的同范围复验：29 项声明断言 PASS，七轮根 Trace 与 11 次模型子调用已由 API 读回验证。逐例输入、真实回复、规则、评分与平台链接见用户验证包（未随本版提供）。原先本地预验及其错误评分版本保持不变。

用户发现上述批次共用框架 thread 后，Suite 补充 trial 独立前缀并重新执行相同案例。当前验收请用 thread 隔离复验包（未随本版提供）：平台已核验 6 个独立 thread、7 个根 Trace、11 次模型调用；29 项断言 PASS。旧记录保留，不改写为隔离通过。
