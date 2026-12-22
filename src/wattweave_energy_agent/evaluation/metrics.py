"""Per-evaluation metrics; callback-visible attempts, never inferred billing."""

from threading import Lock
from time import perf_counter
from types import TracebackType
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult


class EvaluationMetrics(BaseCallbackHandler):
    """One collector per Agent/Judge invocation group, including parser retries."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._calls: dict[UUID, dict[str, Any] | None] = {}
        self._errors: set[UUID] = set()
        self._start: float | None = None
        self._duration: float | None = None
        self._status = "NOT_STARTED"

    def __enter__(self) -> "EvaluationMetrics":
        self._start = perf_counter()
        self._status = "RUNNING"
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        assert self._start is not None
        self._duration = perf_counter() - self._start
        self._status = "ERROR" if exc_type else "COMPLETED"

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[Any], *, run_id: UUID,
        **kwargs: Any,
    ) -> None:
        with self._lock:
            self._calls[run_id] = None

    def on_llm_start(
        self, serialized: dict[str, Any], prompts: list[str], *, run_id: UUID,
        **kwargs: Any,
    ) -> None:
        with self._lock:
            self._calls[run_id] = None

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        # Eval uses one input per model call. Unknown/batched output stays unavailable.
        usage = None
        if len(response.generations) == 1 and response.generations[0]:
            message = getattr(response.generations[0][0], "message", None)
            usage = getattr(message, "usage_metadata", None)
        with self._lock:
            self._calls[run_id] = usage

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        with self._lock:
            self._calls.setdefault(run_id, None)
            self._errors.add(run_id)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            usages = [value for value in self._calls.values() if value is not None]
            observed = None
            if usages:
                caches = [u.get("input_token_details", {}).get("cache_read") for u in usages]
                observed = {
                    "inputTokens": sum(u["input_tokens"] for u in usages),
                    "outputTokens": sum(u["output_tokens"] for u in usages),
                    "totalTokens": sum(u["total_tokens"] for u in usages),
                    "cacheReadTokens": sum(caches) if all(c is not None for c in caches) else None,
                }
            return {
                "schemaVersion": "1.0.0", "executionStatus": self._status,
                "durationSeconds": self._duration, "modelCalls": len(self._calls),
                "modelErrors": len(self._errors), "callsWithUsage": len(usages),
                "usage": observed if len(usages) == len(self._calls) else None,
                "observedUsage": observed, "cost": None,
                "scope": "LangChain callback-visible calls; SDK-internal retries not observable",
            }
