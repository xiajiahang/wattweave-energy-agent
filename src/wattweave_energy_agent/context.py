"""Invocation-scoped trusted business context.

The authenticated WATTWEAVE gateway supplies ``user_id``, ``plant_id``, and the
Plant ``timezone`` with every invocation. User and Plant identifiers remain
model-invisible. The timezone and one frozen Plant-local date are rendered
into the System Message so the model can interpret calendar expressions.

See ``docs/design/home-energy-agent-architecture-refactor.md`` Decision 1.
The Agent sits behind the gateway and does not repeat user authentication or
Plant authorization — identity binding at the model boundary protects
request integrity only.

The :func:`thread_id_for` helper derives a LangGraph ``thread_id`` that
encodes the user and the Plant; switching Plants always opens a new thread,
which is how DeepAgents invalidates stale context.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class AgentRuntimeContext:
    """Trusted runtime context supplied by the authenticated WATTWEAVE gateway.

    Attributes:
        user_id: Stable identifier of the signed-in user. Consumed by
            internal conversation/memory/user-isolation logic only.
        plant_id: Gateway-selected Plant. Consumed by runtime-aware Tools
            and middleware (Plant Tool Adapter injection) only.
        timezone: IANA timezone of the selected Plant. Rendered with the
            per-turn date for the model and read by the current-time Tool.
        turn_date: Plant-local date frozen at the start of a user turn.
        conversation_id: Server-validated chat identity; model-invisible file namespace.
    """

    user_id: str
    plant_id: str
    timezone: str
    turn_date: date | None = None
    conversation_id: str | None = None

    def __post_init__(self) -> None:
        """Reject malformed trusted context at the Agent boundary."""
        for name in ("user_id", "plant_id", "timezone"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
        if self.conversation_id is not None and (
            not isinstance(self.conversation_id, str) or not self.conversation_id
        ):
            raise ValueError("conversation_id must be a non-empty string")
        ZoneInfo(self.timezone)

    def for_turn(self, clock: Callable[[], datetime] | None = None) -> AgentRuntimeContext:
        """Freeze the Plant-local date once when a user turn starts."""
        instant = clock() if clock is not None else datetime.now(UTC)
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("Agent clock must return a timezone-aware datetime")
        return AgentRuntimeContext(
            user_id=self.user_id,
            plant_id=self.plant_id,
            timezone=self.timezone,
            conversation_id=self.conversation_id,
            turn_date=instant.astimezone(ZoneInfo(self.timezone)).date(),
        )


def thread_id_for(ctx: AgentRuntimeContext) -> str:
    """Derive a deterministic LangGraph ``thread_id`` for this context.

    Explicit conversations append ``:conversation:{conversation_id}`` to the
    legacy ``plant:{plant_id}:user:{user_id}`` identity.
    """
    base = f"plant:{ctx.plant_id}:user:{ctx.user_id}"
    return f"{base}:conversation:{ctx.conversation_id}" if ctx.conversation_id else base


def artifact_namespace(ctx: AgentRuntimeContext) -> tuple[str, ...]:
    """Scope file content using gateway-validated identity, never model/config input."""
    if not ctx.conversation_id:
        raise ValueError("Conversation artifacts require a trusted conversation_id")
    return ("wattweave", "conversation-artifacts", ctx.user_id, ctx.plant_id, ctx.conversation_id)
