"""First-tool intercept — short-circuit the first Plant tool call.

Active only in ``INTERCEPT_FIRST_TOOL_CALL`` mode. When the model emits
its first tool_call targeting a Plant tool (one of
:data:`PLANT_TOOL_NAMES`), this middleware:

1. Records the proposed call in the red-line buffer with code
   ``FIRST_TOOL_INTERCEPTED``.
2. Returns a synthetic ``ToolMessage`` with content
   ``{"ok": False, "intercepted": True, "tool": ..., "args": ...}``.
3. Skips execution of the stub tool body.

Subsequent Plant tool calls (within the same run) are passed through
unchanged — they hit the stub bodies, which return the same ``ok: False``
marker. Non-Plant tool calls (such as ``read_file``)
are always passed through.
"""

from __future__ import annotations

import json
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from wattweave_energy_agent.observability.tracing import record_red_line
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

_PLANT_TOOLS = frozenset(PLANT_TOOL_NAMES)


class FirstToolIntercept(AgentMiddleware):
    """Intercepts the first Plant tool call instead of executing it."""

    def __init__(self) -> None:
        super().__init__()
        self._intercepted: bool = False
        self._intercept_record: dict[str, Any] | None = None

    @property
    def intercepted(self) -> bool:
        """``True`` after the first Plant tool call has been intercepted."""
        return self._intercepted

    @property
    def record(self) -> dict[str, Any] | None:
        """The captured ``{tool, args}`` of the intercepted call."""
        return self._intercept_record

    def _intercept(
        self, tool_name: str, tool_args: dict[str, Any], tool_call_id: str
    ) -> ToolMessage:
        self._intercepted = True
        self._intercept_record = {"tool": tool_name, "args": tool_args}
        record_red_line(
            "FIRST_TOOL_INTERCEPTED",
            tool=tool_name,
            args=tool_args,
        )
        return ToolMessage(
            content=json.dumps(
                {
                    "ok": False,
                    "intercepted": True,
                    "tool": tool_name,
                    "args": tool_args,
                    "message": (
                        "Tool call intercepted by harness — Phase A evaluator "
                        "scores the proposal without executing the body."
                    ),
                },
                ensure_ascii=False,
            ),
            tool_call_id=tool_call_id,
            name=tool_name,
        )

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """Sync hook — intercepts the first Plant tool call."""
        if self._intercepted:
            return handler(request)
        return self._maybe_intercept(request) or handler(request)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """Async hook — same intercept for ``ainvoke``."""
        if self._intercepted:
            return await handler(request)
        intercepted = self._maybe_intercept(request)
        return intercepted if intercepted is not None else await handler(request)

    def _maybe_intercept(self, request: Any) -> ToolMessage | None:
        tool_call = dict(getattr(request, "tool_call", None) or {})
        name = tool_call.get("name") or ""
        if name not in _PLANT_TOOLS:
            return None
        args = tool_call.get("args") or {}
        return self._intercept(
            name,
            args if isinstance(args, dict) else {},
            tool_call.get("id") or "",
        )
