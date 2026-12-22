"""Read the trusted Plant-local clock only when exact time is needed."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from wattweave_energy_agent.context import AgentRuntimeContext


def build_current_time_tool(clock: Callable[[], datetime] | None = None) -> BaseTool:
    read_clock = clock or (lambda: datetime.now(UTC))

    @tool("get_current_time")
    def get_current_time(runtime: ToolRuntime[AgentRuntimeContext]) -> dict[str, str | bool]:
        """Get Plant-local clock time for exact times or rolling-hour windows."""
        instant = read_clock()
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("Agent clock must return a timezone-aware datetime")
        context = runtime.context
        local = instant.astimezone(ZoneInfo(context.timezone))
        result: dict[str, str | bool] = {"currentTime": local.isoformat()}
        if context.turn_date is not None and local.date() != context.turn_date:
            result["crossedTurnDate"] = True
            result["turnDate"] = context.turn_date.isoformat()
        return result

    return get_current_time
