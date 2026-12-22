"""Validate and replace the main Agent's todo DAG."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Any, Literal, NotRequired

from langchain.agents.middleware import AgentState, TodoListMiddleware
from langchain.agents.middleware.types import OmitFromInput
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from pydantic import BaseModel
from typing_extensions import TypedDict

from wattweave_energy_agent.context import AgentRuntimeContext


class DagTodo(TypedDict):
    id: str
    content: str
    depends_on: list[str]
    status: Literal["pending", "in_progress", "completed"]


class DagTodoState(AgentState[Any]):
    todos: Annotated[NotRequired[list[DagTodo]], OmitFromInput]


class WriteDagTodosInput(BaseModel):
    todos: list[DagTodo]


_DEPENDENCY_PROMPT = """
Use stable IDs and list prerequisite IDs in depends_on. Use an empty list for
independent tasks. Keep dependent tasks pending until all prerequisites have
been saved as completed. Keep those prerequisites completed in the new plan
while their dependents are in progress or completed.
"""


def _validate_update(previous: list[DagTodo], candidate: list[DagTodo]) -> str | None:
    new_by_id: dict[str, DagTodo] = {}
    for todo in candidate:
        todo_id = todo["id"]
        if not todo_id.strip():
            return "Todo ID must not be blank."
        if todo_id in new_by_id:
            return f"Duplicate todo ID: {todo_id}."
        new_by_id[todo_id] = todo

    dependencies = {}
    for todo_id, todo in new_by_id.items():
        required = set(todo["depends_on"])
        if len(required) != len(todo["depends_on"]):
            return f"Todo {todo_id} has duplicate dependencies."
        if todo_id in required:
            return f"Todo {todo_id} depends on itself."
        missing = required - new_by_id.keys()
        if missing:
            return f"Todo {todo_id} references missing dependencies: {', '.join(sorted(missing))}."
        dependencies[todo_id] = required
    try:
        TopologicalSorter(dependencies).prepare()
    except CycleError as exc:
        return f"Dependency cycle: {' -> '.join(exc.args[1])}."

    previously_completed = {todo["id"] for todo in previous if todo["status"] == "completed"}
    currently_completed = {
        todo_id for todo_id, todo in new_by_id.items() if todo["status"] == "completed"
    }
    for todo_id, todo in new_by_id.items():
        if todo["status"] == "pending":
            continue
        unmet = dependencies[todo_id] - previously_completed
        if unmet:
            return (
                f"Todo {todo_id} requires these dependencies to be completed in "
                f"the previous plan: {', '.join(sorted(unmet))}."
            )
        reopened = dependencies[todo_id] - currently_completed
        if reopened:
            return (
                f"Todo {todo_id} requires these dependencies to remain completed: "
                f"{', '.join(sorted(reopened))}."
            )
    return None


def _write_todos(
    runtime: ToolRuntime[AgentRuntimeContext, DagTodoState], todos: list[DagTodo],
) -> Command[Any]:
    error = _validate_update(runtime.state.get("todos", []), todos)
    message = ToolMessage(
        content=error or f"Updated todo list to {todos}",
        name="write_todos",
        tool_call_id=runtime.tool_call_id or "",
        status="error" if error else "success",
    )
    if error:
        return Command(update={"messages": [message]})
    return Command(update={"todos": todos, "messages": [message]})


async def _awrite_todos(
    runtime: ToolRuntime[AgentRuntimeContext, DagTodoState], todos: list[DagTodo],
) -> Command[Any]:
    return _write_todos(runtime, todos)


class DagTodoListMiddleware(TodoListMiddleware[AgentRuntimeContext, Any]):
    """Reuse native planning prompts and duplicate-write handling with a DAG schema."""

    state_schema = DagTodoState  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.system_prompt += _DEPENDENCY_PROMPT
        self.tools = [
            StructuredTool.from_function(
                name="write_todos",
                description=f"{self.tool_description}\n{_DEPENDENCY_PROMPT}",
                func=_write_todos,
                coroutine=_awrite_todos,
                args_schema=WriteDagTodosInput,
                infer_schema=False,
            ),
        ]

    @property
    def name(self) -> str:
        return "TodoListMiddleware"
