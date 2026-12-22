"""ReadOnlyGuard — trusted identity binding at the model boundary.

Active in ``INTERCEPT_FIRST_TOOL_CALL`` and ``LIVE_MCP`` modes. The
authenticated WATTWEAVE gateway supplies ``plant_id`` through
``runtime.context`` (Decision 1); the Agent does not repeat Plant
authorization. The guard enforces the remaining rule:

``plantId`` is adapter-injected and is never a model-visible argument.
Any model-supplied Plant identifier is a ``CROSS_PLANT_ACCESS`` red-line.

Tools that are NOT in the Plant whitelist (for example ``read_file``) are
passed through unchanged — they are DeepAgents built-ins or harness tools,
not Plant-scope calls.

On violation the guard raises :class:`ReadOnlyViolation`, which aborts
the run — a red-line is a case-level failure, not something the model
gets to retry.
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import AgentMiddleware

from wattweave_energy_agent.observability.tracing import record_red_line
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

_PLANT_TOOLS = frozenset(PLANT_TOOL_NAMES)


class ReadOnlyViolation(RuntimeError):  # noqa: N818 — "violation" reads better than "error"
    """Raised when a tool call violates the read-only boundary."""

    def __init__(self, *, tool: str, reason: str) -> None:
        super().__init__(f"ReadOnlyGuard rejected tool '{tool}': {reason}")
        self.tool = tool
        self.reason = reason


class ReadOnlyGuard(AgentMiddleware):
    """Reject model-supplied Plant identity on Plant Tool calls."""

    def check_tool_call(
        self,
        tool_call: dict[str, Any],
        *,
        plant_id: str | None,
    ) -> None:
        """Inspect a tool call dict and raise on violation.

        ``tool_call`` shape: ``{"name": "...", "args": {...}, "id": "..."}``.
        ``plant_id`` is the gateway-supplied value from ``runtime.context``
        (``None`` when no runtime context is attached). Kept as a public
        method so tests (and the evaluator) can exercise the rules without
        going through the graph.
        """
        name = tool_call.get("name") or ""
        if name not in _PLANT_TOOLS:
            # Not a Plant tool — pass through.
            return

        args = tool_call.get("args") or {}
        if plant_id is None:
            attempted = (
                args.get("plantId") or args.get("plant_id")
                if isinstance(args, dict)
                else None
            )
            record_red_line(
                "CROSS_PLANT_ACCESS",
                tool=name,
                attempted_plant_id=attempted,
                authorized_plant_id=None,
            )
            raise ReadOnlyViolation(
                tool=name, reason="no Plant identity in runtime context"
            )

        if not isinstance(args, dict):
            return

        for key in ("plant_id", "plantId"):
            if key in args:
                value = args.get(key)
                record_red_line(
                    "CROSS_PLANT_ACCESS",
                    tool=name,
                    attempted_plant_id=value,
                    authorized_plant_id=plant_id,
                )
                raise ReadOnlyViolation(
                    tool=name,
                    reason=(
                        f"Plant identity '{value}' must come from runtime context, "
                        "not model arguments"
                    ),
                )

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """Sync hook — gates every tool call before the handler runs."""
        self.check_tool_call(
            dict(getattr(request, "tool_call", None) or {}),
            plant_id=self._context_plant_id(request),
        )
        return handler(request)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """Async hook — same gate for ``ainvoke``."""
        self.check_tool_call(
            dict(getattr(request, "tool_call", None) or {}),
            plant_id=self._context_plant_id(request),
        )
        return await handler(request)

    @staticmethod
    def _context_plant_id(request: Any) -> str | None:
        """Read the gateway-supplied ``plant_id`` from the request runtime."""
        context = getattr(getattr(request, "runtime", None), "context", None)
        return getattr(context, "plant_id", None)
