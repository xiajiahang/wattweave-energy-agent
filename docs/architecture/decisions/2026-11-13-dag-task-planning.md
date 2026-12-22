# 主 Agent 使用 DAG 待办管理任务计划

状态为已采纳。日期为 2026-11-13。

LIVE_MCP 主图通过 `DagTodoListMiddleware` 扩展 LangChain 的
[TodoListMiddleware](https://reference.langchain.com/python/langchain/agents/middleware/todo/TodoListMiddleware)。
保留 `write_todos` 整表更新和单次模型响应至多写入一次的约定，增加稳定任务 ID、依赖和提交前的依赖校验。同一会话通过 Checkpointer 保留待办，直到下一次成功更新。分析子图不注册计划工具，通过原生 `task` 接收委派目标与必要证据。

中间件用已保存计划判断依赖是否完成。上游完成后，模型须在下一次提交中推进下游。候选计划也必须保留进行中或已完成任务所需的前置完成状态。一次提交内的任务列表顺序不影响结果。允许同批完成上游并启动下游则需要定义批内顺序和相应的过渡校验。无论校验涉及多少项，一次提交只产生一个计划版本。

计划约束待办状态。主 Agent 根据结果申报完成，继续使用原生 Tool 推进工作。执行调度、工具调用拦截和结果验真属于其他边界。详细规则见[Agent 设计](../../design/agent-design.md#51-dag-任务规划)。
