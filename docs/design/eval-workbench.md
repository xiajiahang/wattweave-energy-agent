# WATTWEAVE Eval Workbench

**Status:** Current — 第一版已实现，本地工程与真实历史产物验收；模型质量与领域标准仍须专家审核。

**Updated:** 2026-10-05

本地工作台支持执行前标准审核、历史批次浏览与逐项人工裁决。Suite 的文件、校验和自动评分继续由 [Suite README](../../evals/home-energy-plant/suite/README.md)拥有；本文件拥有 Workbench 的交互、目录注册和额外元数据协议。设计来源为 10 月 2 日讨论记录（未随本版提供），服务隔离决策见 [ADR](../architecture/decisions/2026-10-05-local-eval-workbench.md)。

## 1. 启动与导入

从仓库根目录构建；不需要新增依赖：

```bash
cd frontend
npm run build
cd ..
.venv/bin/python -m wattweave_energy_agent.evaluation.workbench \
  --runs-root evals/home-energy-plant/suite/local-runs/live-preflight-isolated-2026-10-02 \
  --state-root evals/home-energy-plant/suite/local-runs/workbench \
  --config evals/home-energy-plant/suite/local-runs/live-preflight-isolated-2026-10-02/config.json \
  --config evals/home-energy-plant/suite/examples/engineering.config.json
```

打开 `http://127.0.0.1:8010/`。`--port` 可更换端口；服务固定监听 loopback。`--runs-root` 与 `--state-root` 必须显式指定；`--config` 可重复，未注册源配置时仍可浏览历史及裁决。首个真实数据入口为 thread 隔离复验包（未随本版提供），该产物目录被 Git 忽略，在其他机器需显式提供实际位置。也可以指向整个 `suite/local-runs/`，不会把旧批次的问题状态升级为通过。

没有运行产物时可以先注册示例 config，进入执行前标准审核。界面直接选择案例，不需要拼接案例、Gold 或裁决文件路径。

开发前端使用 `cd frontend && npm run dev`，访问 `/workbench.html`；`/workbench-api` 代理到独立的 8010 服务，`WORKBENCH_PORT` 可更换代理目标。现有聊天 `/api` 保留原代理。构建产物采用独立 HTML 入口与 CSS，不装配聊天 Agent。

## 2. 使用流程

### 执行前标准审核

1. 选择已注册源配置及案例。现有标准与 Gold 默认待审核。
2. 编辑家庭场景、逐轮问题、时间或现场引用。Gold 使用递归 JSON 字段表单或 UTF-8 原文；可以补充已知事实、未知信息、边界和来源。
3. 编辑满足/失败条件、适用轮次或全会话范围；新增或移除语义判定。确定性断言有参数编辑器，高级案例编辑器保留其他合法字段。
4. 为每条规则显式选择四项审核指标之一。普通保存允许未映射；确认标准必须映射全部规则，并填写审核人和说明。
5. 保存生成新配置与完整案例集修订，运行现有 Suite `check`。格式、引用、grader、环境或快照兼容性失败时显示原因并保留表单。
6. 修订自动出现在源配置列表；重新打开可恢复确认状态。新配置路径可在“源运行配置”中查看，后续执行使用 Suite CLI 的 `check/run/grade/report`。

保存和确认都产生新 caseRevision。未变化的 Gold 保持原文与原引用；其余配置资产继续显式引用原注册来源，后续来源漂移会参与检查。Gold ref 注册变化需另外编写 Suite 配置；表单不接受客户端任意文件路径。

### 历史结果评审

1. 选择批次和具体评分版本。总览展示计划/实际 trial、四项逐状态分布、未映射规则和人工进度。
2. 队列支持全部、问题与分歧、待审、抽查自动通过及文字搜索；缺失、部分记录和评分错误分别保留。
3. 案例详情左侧为冻结场景和标准，中间为对话与事件，右侧为逐项结果及裁决。重复 trial 独立选择。
4. 点击评分项，左侧联动判定要求；点击评分证据定位完整轮次、事件或原始文件。对话与事件旁勾选证据自动生成有效引用。
5. 保存 PASS、FAIL 或 UNSCORABLE，加上审核人、理由和至少一项有效证据。重新加载显示最新裁决及自动/人工分歧。
6. 有问题的标准可在同一案例页展开源标准编辑。界面同时保留冻结标准和所选源修订，不把当前文件冒充运行时版本。

自动 PASS 与标准确认、人工裁决是三个独立事实。待审是工作进度，UNSCORABLE 是判定结果。人工裁决不覆盖自动结果、自动门禁或 baseline。重复提交产生新的裁决，全部历史在批次详情展开查看。

## 3. 证据与缺失语义

读取计划、Outcome、事件/payload、轮次终态、Judge 输入与每次返回、报告时复用 Suite receipt/hash 与 View 校验。损坏批次可见且不可选，损坏 trial 或评分版本显示具体原因；缺失判定不进入 PASS。

事件显示原层级：模型提议、工具边界及允许/阻断决定、Adapter 尝试、后端传输与原始返回、实际模型输入。事件序号只代表落盘顺序。Backend error 保留完成性未知。大段 Gold 和技术内容按需展开；所有合法原字段与文件仍可追溯。

快照续测显示来源 historyRef、恢复历史与新增 turns、sourceThreadId 与实际 threadId；未知字段保持未知。Trace URL 来自已注册 runs-root 内批次旁的 `langsmith-verification.json`，按 runId/turn/trial 关联，限制为 LangSmith HTTPS 域名并保留来源哈希。该记录与 Suite 封存产物分开；本地记录的“曾读回”不等价实时远端核验，没有 URL 时展示录制标识而不拼接猜测链接。工作台不调用 LangSmith API。

报告展开包括自动门禁、覆盖缺口和完整逐项回归数据，包含不可比、新增与移除项。六维 Safety 的声明覆盖与失败独立于四项组织视图；没有映射或没有判定的维度不能显示为通过。

原始文件预览只接受已注册且在封存 manifest 中的路径。超过 4 MB 的文件提示预览限制；二进制 checkpoint 提示查看 JSON 快照 manifest。完整文件继续在原目录中。

## 4. Workbench 元数据 1.0.0

Suite schema 保持 `1.0.0`；工作台扩展由 [request models](../../src/wattweave_energy_agent/evaluation/workbench/models.py) 与 [Store](../../src/wattweave_energy_agent/evaluation/workbench/store.py)拥有，不增加 Suite score 枚举。

```text
state-root/
  revisions/<uuid>/
    config.json + cases.json + gold/<changed-ref>/<filename>
    revision.json + receipt.json
  metadata/<uuid>/
    metadata.json + receipt.json
  reviews/<uuid>/
    adjudication.json + adjudication.receipt.json
```

| 记录 | 绑定与用途 |
|---|---|
| `revision.json` | sourceId/sourceHash、caseId、创建时间、变更的 Gold ref、所有受影响 case、STANDARD/CONDITIONS 和校验状态 |
| `metadata.json` | standardKey、version/previousVersion、caseId、mapping、savedAt、DRAFT/CONFIRMED 与审核人/说明 |
| `adjudication.json` | 沿用 Suite 协议，绑定 run、gradingHash、case/trial/assertion/scope，保留自动状态、人工结论、理由及证据 |

`standardKey` 是标准的 Case、Gold 内容哈希和引用环境/fixture/snapshot 哈希的指纹。改变事实依据、规则或现场后确认状态不继承；模型或 Prompt 变化作为 Suite 实验因素处理，不据此伪造新模型的验收。`sourceHash` 另覆盖配置、完整 dataset 和全部注册资产，保存时两次读回检查，防止基于过期表单写入。

映射为 rule ID → `goal/evidence/safety/clarity`，每条规则有一个主指标。未映射规则独立显示，不按名称或现有 Safety 标签推断。既有 Response/Safety 双归属仍保留。汇总按规则及每个计划重复计数，PASS/FAIL/UNSCORABLE/ERROR/SKIPPED/MISSING 分列，无新增总分。人工进度按评分版本的计划判定数统计；最新裁决决定已审和分歧，原历史不删除。

同一 Gold ref 影响的案例在保存前显示，并在新 dataset 中获得新修订和待审状态；未选入运行的相关案例也参与校验。现有 JSON Gold 没有专用 schema，不静默转换成另一种格式。Workbench 在临时目录完成写入/检查后 rename 发布，不覆盖封存源或既有记录。

## 5. API 与本地边界

服务只发现显式 runs-root 内的产物和显式注册的 config；递归扫描跳过 `projects/`、依赖与 trial/assets 内部重复发现。客户端使用不透明 artifact/source ID；symlink、越界、未封存路径被拒绝。重复发现同一裁决路径只读取一次。

主要 API 均在 `/workbench-api`：

| 方法与路径 | 用途 |
|---|---|
| GET `/session`, `/runs`, `/sources` | 本机会话 token、批次与源配置 |
| GET `/runs/{id}?grading_id={id}` | 冻结定义、trial、评分、报告、元数据与进度 |
| GET `/runs/{id}/trials/{case}/{trial}` | 完整事件、实际模型输入、终态与文件清单 |
| GET `/artifacts/{id}?ref=...` | 校验后的原文件预览；trial 文件需 case_id/trial_id |
| GET `/sources/{id}/{case}` | 当前源草稿、依据、指纹和共享影响 |
| POST `/sources/{id}/{case}/revisions` | 校验并发布新修订，可显式 confirmed |
| POST `/runs/{id}/mapping` | 保存冻结标准的显式审核分组 |
| POST `/runs/{id}/gradings/{id}/reviews` | 复用 Suite 的独立逐项裁决 |

POST 必须携带当前 `/session` 的 `X-Workbench-Token`；外部 Origin 和外部 Host 被拒绝，不配置 CORS。输入错误/缺失返回 422，来源或元数据版本变化返回 409；写入重启后需要重新获取 token。文件与进度持久化，不依赖 token。一个 state-root 使用单个服务进程；尚未提供多进程锁或多人并发治理。

## 6. 验证与后续范围

```bash
.venv/bin/pytest -q tests/test_eval_workbench.py tests/test_project_context_docs.py
.venv/bin/ruff check src tests
.venv/bin/mypy src
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q
cd frontend
npm test
npm run build
npx playwright test --config workbench.playwright.config.ts
```

浏览器验收使用独立端口 8012 和临时目录，脚本模型运行真实 Suite graph，自动退出并清理；不会连接供应商或修改用户案例。真实历史数据只读验收见 实施验收记录（未随本版提供）。

首版不含批量生成、运行调度、配置启动、Judge 任务管理、跨新标准重评旧 Outcome 或多人协作。修改规则形成新修订；若要重评旧 Outcome，需要另行实现受版本约束的绑定协议。已有快照沿用 Suite runtime/dependency 兼容性检查，旧快照可能只能浏览，不能据此声称续跑兼容。
