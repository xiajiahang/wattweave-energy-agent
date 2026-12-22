# 会话过程性文件：存储、隔离与权限迭代决策

**状态：** 2026-10-03 已实施；确定性工程验收，模型效果待验收

**日期：** 2026-10-01；方案更新：2026-10-03

**范围：** Agent 文件 Backend、工具结果卸载、历史归档和聊天生命周期

## 1. 背景与决策时实现

2026-10-01 决策时，`agent.py::_runtime_backend()` 使用 CompositeBackend：默认虚拟根映射
`skills/`，`/shared/` 映射 `shared/`，两者均为 virtual-mode FilesystemBackend。
没有配置 FilesystemPermission 或文件工具 allowlist。
运行资料尚未通过模型文件工具权限设为只读。

CompositeBackend 未配置独立 artifacts_root，默认 `/`；Deep Agents 的
large_tool_results 和 conversation_history 因此写入默认文件根。
当前没有按用户、Plant、聊天隔离这些文件。
HTTP/CLI 已使用 PostgreSQL Checkpointer，但没有注入持久 Store；
Checkpoint 持久化不保证文件引用对应的内容可跨进程或跨实例恢复。

这些结论基于本地 Deep Agents 0.7.13 和当前代码。实现时需重新核对依赖 API。

## 2. 已确定方案

版本化 Skill、共享知识和机器契约继续由 FilesystemBackend 提供，模型只读。
过程性文件采用 StoreBackend，底层使用持久 PostgreSQL Store。
两者通过 CompositeBackend 组合，默认根为会话 Store，Skills 和知识资料显式只读挂载，保留现有运行资料路径：

### 文件系统介质与能力图示

| 虚拟区域 | Backend / 存储介质 | 模型能力 | 写入方 / 用途 |
|---|---|---|---|
| 固定 Skill 路径（如 `/home-energy-analysis/`） | FilesystemBackend / 文件系统 `skills/` 下对应目录 | 列举、搜索、读取 | 项目发布流程 / 共享专项方法与专属资料 |
| `/shared/` | FilesystemBackend / 文件系统 `shared/` | 列举、搜索、读取 | 项目发布流程 / 共享知识和契约 |
| `/` 默认根（未匹配资料挂载的路径） | StoreBackend / 持久 PostgreSQL Store | 列举、搜索、读取 | 框架内部 / 当前聊天的虚拟文件空间 |
| `/artifacts/` | 默认 StoreBackend / 持久 PostgreSQL Store | 列举、搜索、读取 | 框架内部 / 工具结果卸载和历史转录 |

模型看到统一的虚拟文件系统；CompositeBackend 根据虚拟路径选择底层介质。
下图使用 ASCII 表示装配关系，路径名称对应实际运行路径：

```text
                   Home Energy Agent (model)
                              |
                   ls / glob / grep / read_file
                              |
                      CompositeBackend
                              |
          +-------------------+-------------------+
          |                   |                   |
    Fixed Skill paths      /shared/        Other paths (default)
          |                   |                   |
   FilesystemBackend  FilesystemBackend      StoreBackend
          |                   |                   |
     skills/<skill>/       shared/            PostgreSQL
     [filesystem]       [filesystem]       [conversation scope]
          |                   |                   ^
     Model: read         Model: read         Model: read
                                                  |
                                       Framework: internal write
                                                  |
                                +-----------------+-----------------+
                                |                                   |
                     /artifacts/large_tool_results/    /artifacts/conversation_history/
                         large tool results                  history transcripts
```

`/artifacts` 是虚拟产物根路径，内容保存为 Store 中的键和值，没有对应的本地磁盘目录。
默认 Backend 具备保存其他过程文件的能力，但当前模型没有写文件工具，不能自主创建分析笔记。
HTTP/CLI 使用持久 PostgreSQL；单元测试和 Eval Suite 使用隔离 InMemoryStore，
Suite 通过快照导出和恢复内容，不提供生产存储的跨进程持久化保证。

显式配置 `artifacts_root="/artifacts"`，框架产物进入
`/artifacts/large_tool_results/` 和 `/artifacts/conversation_history/`。
该配置只决定框架产物路径，不重定向模型指定的任意文件路径；未匹配资料挂载的路径由默认 Store 接收。
大工具结果按处理后的 tool_call_id 命名；摘要转录按状态中的 session UUID 命名并累计追加。
不开放模型主动创建过程文件。
Checkpoint 与 Store 可以共用 PostgreSQL 服务，但使用各自组件和表；
不得以 InMemoryStore 代替持久 Store。

## 3. 隔离和身份

隔离单位为用户 + Plant + conversation_id，同一 Plant 可以有多个独立聊天。
Store namespace 由可信服务端上下文生成：

```text
PostgreSQL Store
  |
  +-- namespace: ("wattweave", "conversation-artifacts",
  |               user_id, plant_id, conversation_id)
  |     |
  |     +-- key: /artifacts/large_tool_results/<sanitized_tool_call_id>
  |     +-- key: /artifacts/conversation_history/session_<uuid>.md
  |     +-- value: file content and metadata (for each key)
```

conversation_id 使用服务端聊天标识，并校验所属用户与 Plant；
不得直接信任模型参数或未经授权校验的客户端标识。
将会话标识作为模型不可见的运行时字段传给 Backend。
不得用仅包含用户和 Plant 的标识合并不同聊天产物。
namespace 是存储分区机制，不替代网关授权或文件工具权限。

## 4. 可操作范围

当前业务只需模型读取、查找资料和已保存证据，文件工具采用最小 allowlist：
`ls`、`glob`、`grep`、`read_file`。
不向模型开放 write_file、edit_file、delete 或 execute。
通过当前版本公开 permissions 配置明确运行资料与产物的模型只读边界。

框架内部的卸载和历史归档直接写 Backend，不依赖模型写文件工具；
需单独验证这些写入与权限配置组合后的行为。
产物删除由服务端负责。未来若需要模型生成分析笔记，单独设计可写工作区。
生产部署还应使用只读资料挂载等宿主侧限制保护版本化文件。

## 5. 生命周期和证据语义

- 文件跟随聊天，独立于单次 turn；后续追问可读取此前产物。
- 多实例和重启后，同一聊天可恢复文件引用；新聊天或切换 Plant 使用不同 namespace。
- 删除聊天时协调清理 Checkpoint、会话业务数据和 Store 产物，支持清理失败后的重试。
- 保留期限跟随聊天数据治理政策；当前期限未确定，不新增独立定时删除策略。
- 先成功保存文件，再交回引用；写入失败不得生成悬空引用。
- 过程性文件保存历史证据，不自动构成跨会话长期记忆或当前家庭事实。
  旧结果仍受时间、新鲜度、覆盖与适用范围约束；当前状态查询取得最新证据。

## 6. 替代方案与取舍

| 方案 | 优点 | 未采用原因或适用边界 |
|---|---|---|
| 全部本地 FilesystemBackend | 简单，调试直观 | 每实例本地磁盘无法保证跨实例恢复，需额外共享与隔离设计 |
| 资料与产物全部 StoreBackend | 存储访问统一 | 版本化资料需要额外导入与发布管理，现有文件发布方式更合适 |
| 产物使用共享持久文件卷 | 可支持跨实例，保留文件工具生态 | 可行替代，但仍需会话目录、访问限制和清理设计；本次选择 namespace 化 Store |
| 只使用 Checkpointer | 已有恢复能力 | 不会自动保存外部文件内容，不能解决引用恢复 |

Store 的代价是数据库访问、容量和清理管理；namespace 不解决并发覆盖。
实施时核对产物键唯一性、重试幂等性、内容大小与同会话并发写入行为。

## 7. 实施顺序与验收

1. 将服务端会话标识接入可信 Runtime Context，确认 CLI 与评估入口的隔离规则。
   HTTP 复用已校验所属关系的聊天 thread_id；CLI 显式提供 conversation_id；评估为每个 trial 生成独立身份。
2. 初始化持久 Store，作为默认 Backend；显式挂载固定资料路径，配置框架产物根。
3. 限制模型文件工具与权限，保护运行资料。
4. 将 Eval Suite 的会话 Store 内容纳入终态快照，恢复到新 trial namespace；旧快照保留兼容性校验。
5. 接入聊天删除清理并处理失败重试。
6. 按以下条件执行确定性验收，再同步当前架构与 Agent 设计文档。

验收条件：

- 同一聊天跨进程、跨实例可读取卸载文件和历史归档。
- 不同用户、Plant、聊天之间不能访问彼此产物。
- 模型不能修改 Skill、共享知识、契约或已保存产物。
- 框架仍可保存产物；失败不产生悬空引用。
- 删除聊天可完成消息与文件清理，失败可重试。
- 现有资料路径、Skill 发现与 Plant 只读边界保持有效。

2026-10-01 仅记录方案；2026-10-03 按更新后的默认 Store 方案实施，不执行 LLM 评测。
后续模型验收需关注摘要与卸载后的证据找回、时间范围保留和任务完成度。


## 8. 2026-10-03 实施边界

- HTTP/CLI 分别装配 AsyncPostgresStore/PostgresStore，与 Checkpointer 共用数据库服务、各自拥有表。
- HTTP 使用已校验所属关系的 thread_id 作为 conversation_id；CLI 交互要求显式提供。
  原三字段 CLI 输入仅保留无消息 wiring check 兼容。
- 固定 Skill 路径显式映射 `skills/` 下目录，`/shared/` 映射知识和共享契约目录；资料不进入 Store。
- 模型仅开放 ls/glob/grep/read_file；公开 permissions 拒绝全部文件写入，框架内部写 Backend 不受模型工具权限影响。
- 生产持久 Checkpointer 不允许静默回退内存 Store；单元测试及 Suite 显式使用内存隔离实例。
  直接 Python handle 的无聊天身份调用使用该 handle 的临时文件身份，不承诺恢复。
- Suite 终态快照带哈希封存 store.json，恢复到新 trial namespace 并读回校验；实现版本兼容性检查保持有效。
- DELETE /threads/{thread_id} 校验所属关系，运行中拒绝；持久删除标记与运行准入共用行锁。
  清理失败保留标记，阻止读取和新运行，原删除接口可重试；前端删除按钮未纳入本次。
- 未发现当前 skills/ 中有旧框架卸载或转录文件；不删除、移动或猜测历史文件归属。

工程验证使用脚本模型、隔离 PostgreSQL schema 和新进程，不调用外部 LLM。

验证结果：Agent 完整确定性套件 391 passed、20 skipped；其中 PostgreSQL 专项
另以显式测试数据库运行，2 passed。真实跨仓 MCP Gate 18 passed；Skill 与契约
检查 32 passed；文档检查 10 passed；Ruff、mypy 和 git diff --check 通过。
大结果卸载测试使用同步 checkpoint durability，避免人工低卸载阈值下异步
检查点写入依赖队列停滞；生产运行的 durability 配置保持原有行为。
