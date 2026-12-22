"""Red-line buffer — context-local record of safety/contract events.

The Agent factory configures the selected process-wide tracing provider.

Usage::

    from wattweave_energy_agent.observability.tracing import record_red_line

    record_red_line("CROSS_PLANT_ACCESS", tool="get_plant_snapshot",
                    attempted="plant_xxx", authorized="plant_yyy")
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wattweave_energy_agent.config import Settings

logger = logging.getLogger("wattweave_energy_agent.observability")


def configure_langsmith(settings: Settings) -> bool:
    """Enable LangChain's standard LangSmith tracing from validated settings."""

    if (
        not settings.enable_tracing
        or settings.tracing_provider != "langsmith"
        or not settings.langsmith_tracing
        or not settings.langsmith_api_key
    ):
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGSMITH_TRACING_V2"] = "false"
        os.environ["LANGCHAIN_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        return False
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_TRACING_V2"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    return True


_langfuse_clients: dict[str, Any] = {}


def configure_tracing(settings: Settings) -> list[Any]:
    """Configure one provider at startup and return inheritable graph callbacks.

    LangSmith uses a standard tracer subclass for trace-only monitoring context.
    Langfuse uses a client per public key and a handler per graph, without a business ID map.
    Different provider/configuration choices require a process restart.
    """
    langsmith_enabled = configure_langsmith(settings)
    if langsmith_enabled:
        from wattweave_energy_agent.observability.monitoring_tracer import MonitoringLangChainTracer

        return [MonitoringLangChainTracer(project_name=settings.langsmith_project)]
    if not settings.enable_tracing or settings.tracing_provider != "langfuse":
        return []
    from urllib.parse import urlsplit

    destination = urlsplit(settings.langfuse_base_url)
    if (
        not settings.langfuse_public_key.strip()
        or not settings.langfuse_secret_key.strip()
        or destination.scheme not in {"http", "https"}
        or not destination.netloc
        or destination.username is not None
        or destination.password is not None
        or destination.query
        or destination.fragment
    ):
        raise ValueError(
            "Langfuse requires LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and an explicit "
            "http(s) LANGFUSE_BASE_URL without credentials, query or fragment"
        )
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    if settings.langfuse_public_key not in _langfuse_clients:
        _langfuse_clients[settings.langfuse_public_key] = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            base_url=settings.langfuse_base_url,
            timeout=5,
        )
    return [CallbackHandler(public_key=settings.langfuse_public_key)]


def flush_tracing() -> None:
    """Flush Langfuse for short-lived callers; never use on the SSE hot path."""
    for client in list(_langfuse_clients.values()):
        try:
            client.flush()
        except Exception:  # noqa: BLE001
            logger.warning("Tracing flush unavailable")


def shutdown_tracing() -> None:
    """Drain process-owned Langfuse clients when the application exits."""
    clients = list(_langfuse_clients.values())
    _langfuse_clients.clear()
    for client in clients:
        try:
            client.shutdown()
        except Exception:  # noqa: BLE001
            logger.warning("Tracing shutdown unavailable")


_red_lines_var: ContextVar[tuple[dict[str, Any], ...]] = ContextVar(
    "wattweave_red_lines", default=()
)

# Keys ``logging.LogRecord`` reserves — ``extra=`` must not contain them.
_LOGGING_RESERVED = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "taskName",
    "message",
    "asctime",
}


def record_red_line(code: str, **fields: Any) -> None:
    """Append a structured red-line event to the active invocation buffer.

    Args:
        code: Stable identifier (e.g. ``CROSS_PLANT_ACCESS``).
        **fields: Arbitrary structured payload. Fields whose names collide
            with ``logging`` reserved keys (e.g. ``args``) are prefixed
            with ``evt_`` in the log record; the buffered event keeps the
            original keys.

    Note:
        LangGraph runs middleware inside child contexts, so
        ``ContextVar`` writes here do not propagate back to the caller.
        The agent factory registers a plain list via
        :func:`add_red_line_sink`; events reach the caller through that
        shared mutable object. The ContextVar buffer is kept for direct
        in-context callers (unit tests, tools).
    """
    event = {"code": code, **fields}
    _red_lines_var.set((*_red_lines_var.get(), event))
    for sink in _sinks:
        sink(event)
    log_extra = {(f"evt_{k}" if k in _LOGGING_RESERVED else k): v for k, v in event.items()}
    logger.warning("wattweave.red_line", extra=log_extra)


_sinks: list[Callable[[dict[str, Any]], None]] = []


def add_red_line_sink(sink: Callable[[dict[str, Any]], None]) -> None:
    """Register a process-lifetime sink for red-line events.

    Used by the agent factory to route events into a per-handle buffer
    that survives the LangGraph context boundary.
    """
    _sinks.append(sink)


def get_red_lines() -> list[dict[str, Any]]:
    """Return and clear the in-context buffer."""
    buf = list(_red_lines_var.get())
    _red_lines_var.set(())
    return buf
