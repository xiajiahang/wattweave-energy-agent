"""Bound agent-model exploration, then allow one natural text response."""

from __future__ import annotations

from typing import Annotated, Any

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain.agents.middleware.types import PrivateStateAttr


class ToolIterationState(AgentState[Any]):
    """Invocation-local count; overwritten when a new user turn starts."""

    completed_model_iterations: int


class AnalysisIterationState(AgentState[Any]):
    completed_model_iterations: Annotated[int, PrivateStateAttr]


class ToolIterationLimit(AgentMiddleware[ToolIterationState, Any]):
    """Disable tools after the configured number of completed model calls."""

    state_schema = ToolIterationState

    def __init__(self, max_tool_iterations: int = 8) -> None:
        if max_tool_iterations < 1:
            raise ValueError("max_tool_iterations must be positive")
        self.max_tool_iterations = max_tool_iterations

    def before_agent(self, state: ToolIterationState, runtime: Any) -> dict[str, Any]:
        return {"completed_model_iterations": 0}

    async def abefore_agent(self, state: ToolIterationState, runtime: Any) -> dict[str, Any]:
        return self.before_agent(state, runtime)

    def after_model(self, state: ToolIterationState, runtime: Any) -> dict[str, Any]:
        return {"completed_model_iterations": state.get("completed_model_iterations", 0) + 1}

    async def aafter_model(self, state: ToolIterationState, runtime: Any) -> dict[str, Any]:
        return self.after_model(state, runtime)

    def wrap_model_call(self, request: Any, handler: Any) -> Any:  # noqa: ANN401
        if request.state.get("completed_model_iterations", 0) >= self.max_tool_iterations:
            request = request.override(tool_choice="none")
        return handler(request)

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:  # noqa: ANN401
        if request.state.get("completed_model_iterations", 0) >= self.max_tool_iterations:
            request = request.override(tool_choice="none")
        return await handler(request)


class AnalysisToolIterationLimit(ToolIterationLimit):
    """Keep the child counter out of the native task result."""

    state_schema = AnalysisIterationState
