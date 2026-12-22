"""Append a Plant-local date layer, stable for each user turn and local day."""

from __future__ import annotations

from typing import Any

from deepagents.middleware._utils import append_to_system_message
from langchain.agents.middleware import AgentMiddleware


def render_current_date_layer(day: str, timezone: str) -> str:
    return f"## Current Plant Date\n\nDate: {day}\nTimezone: {timezone}"


class CurrentTimeInjector(AgentMiddleware):
    """Render the invocation's date, never a changing per-model-call clock."""

    def _date(self, request: Any) -> str:  # noqa: ANN401
        context = request.runtime.context
        if context.turn_date is None:
            raise ValueError("Agent turn date must be prepared before the model call")
        return str(context.turn_date.isoformat())

    def wrap_model_call(self, request: Any, handler: Any) -> Any:  # noqa: ANN401
        context = request.runtime.context
        system_message = append_to_system_message(
            request.system_message,
            render_current_date_layer(self._date(request), context.timezone),
        )
        return handler(request.override(system_message=system_message))

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:  # noqa: ANN401
        context = request.runtime.context
        system_message = append_to_system_message(
            request.system_message,
            render_current_date_layer(self._date(request), context.timezone),
        )
        return await handler(request.override(system_message=system_message))
