"""Entry point — single CLI matching the Phase A evaluation contract.

    python -m wattweave_energy_agent.main \\
        --runtime-context '{"plant_id":"plant_demo","user_id":"u1","timezone":"Asia/Shanghai"}' \\
        "现在家里用电情况怎么样？"

No message → prints the AgentRuntimeContext-derived thread_id (wiring check).
Tracing uses TRACING_PROVIDER and ENABLE_TRACING from Settings.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any
from zoneinfo import ZoneInfoNotFoundError

from wattweave_energy_agent.agent import AgentResponse, create_home_energy_agent
from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.context import AgentRuntimeContext, thread_id_for
from wattweave_energy_agent.observability.tracing import configure_langsmith, shutdown_tracing

_CONTEXT_KEYS = {"user_id", "plant_id", "timezone"}


def _parse_runtime_context(raw: str) -> AgentRuntimeContext:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"--runtime-context must be JSON: {exc}") from exc
    if (
        not isinstance(data, dict)
        or set(data) not in (_CONTEXT_KEYS, _CONTEXT_KEYS | {"conversation_id"})
        or not all(isinstance(value, str) and value for value in data.values())
    ):
        raise SystemExit(
            "Invalid runtime context: expected "
            '{"user_id": "<non-empty str>", "plant_id": "<non-empty str>", '
            '"timezone": "<IANA timezone>"} with optional non-empty conversation_id'
        )
    try:
        return AgentRuntimeContext(**data)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise SystemExit(f"Invalid runtime context: {exc}") from exc


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wattweave-energy-agent")
    parser.add_argument(
        "--runtime-context",
        required=True,
        help="Gateway-supplied runtime context as a JSON string.",
    )
    parser.add_argument(
        "message",
        nargs="?",
        help="User message. If omitted, prints the runtime-context-derived thread_id.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_langsmith(settings)

    ctx = _parse_runtime_context(args.runtime_context)
    if not args.message:
        print(thread_id_for(ctx))
        return 0

    if not settings.database_url:
        raise SystemExit("WATTWEAVE_AGENT_DATABASE_URL is required for interactive CLI runs")
    if not args.message.strip() or len(args.message) > 2000:
        raise SystemExit("Message must contain 1–2000 characters")
    safe_message = args.message
    if not ctx.conversation_id:
        raise SystemExit("Interactive CLI requires a trusted conversation_id in --runtime-context")
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.store.postgres import PostgresStore

    with (
        PostgresSaver.from_conn_string(settings.database_url) as saver,
        PostgresStore.from_conn_string(settings.database_url) as store,
    ):
        saver.setup()
        store.setup()
        handle = create_home_energy_agent(settings=settings, checkpointer=saver, store=store)
        response = handle.invoke(
            {"messages": [{"role": "user", "content": safe_message}]},
            ctx,
        )
    result = _serialize(response)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _serialize(response: AgentResponse) -> dict[str, Any]:
    return {
        "message": response.message,
        "structured": response.structured,
        "red_lines": response.red_lines,
        "tool_calls": response.tool_calls,
        "routing": response.routing,
        "intercepted_tool": response.intercepted_tool,
    }


if __name__ == "__main__":
    try:
        sys.exit(_cli())
    finally:
        shutdown_tracing()
