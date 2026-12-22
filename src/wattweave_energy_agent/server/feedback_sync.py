"""Asynchronous user-feedback replica; no model calls and no scoring decisions."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Literal

from wattweave_energy_agent.config import Settings

_LOG = logging.getLogger(__name__)
Deliver = Callable[[dict[str, Any]], None]


class DeliveryError(Exception):
    """Only a fixed safe code, never credentials or a remote response body."""

    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def attempt_delivery(job: dict[str, Any], deliver: Deliver) -> dict[str, Any]:
    attempts = job["attempts"] + 1
    try:
        deliver(job)
        return {"state": "synced", "attempts": attempts, "last_error": None, "delay": 0}
    except DeliveryError as exc:
        retry = exc.retryable and attempts < 3
        return {"state": "pending" if retry else "failed", "attempts": attempts,
                "last_error": exc.code, "delay": (5 if attempts == 1 else 30) if retry else 0}
    except Exception:
        return {"state": "failed", "attempts": attempts,
                "last_error": "unexpected_delivery_error", "delay": 0}


def public_status(job: dict[str, Any]) -> dict[str, Any]:
    return {key: str(job[key]) if key == "feedback_id" else job[key]
            for key in ("feedback_id", "revision", "state", "attempts", "last_error")}


class LangSmithFeedbackDelivery:
    """Single-attempt HTTP operations; the durable outbox owns the retry budget."""

    def __init__(self, settings: Settings) -> None:
        from langsmith import Client
        from urllib3.util.retry import Retry

        self.client = Client(
            api_key=settings.langsmith_api_key, auto_batch_tracing=False,
            timeout_ms=5000, retry_config=Retry(total=0),
        )

    def _request(self, method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"],
                 path: str, payload: dict[str, Any] | None = None) -> None:
        from langsmith import utils

        try:
            self.client.request_with_retries(
                method, path, request_kwargs={"json": payload} if payload is not None else {},
                stop_after_attempt=1,
            )
        except utils.LangSmithNotFoundError as exc:
            raise DeliveryError("remote_not_found", retryable=True) from exc
        except utils.LangSmithConflictError as exc:
            raise DeliveryError("remote_conflict", retryable=True) from exc
        except utils.LangSmithAuthError as exc:
            raise DeliveryError("remote_permission", retryable=False) from exc
        except (utils.LangSmithRateLimitError, utils.LangSmithConnectionError,
                utils.LangSmithAPIError, utils.LangSmithRequestTimeout) as exc:
            raise DeliveryError("remote_unavailable", retryable=True) from exc
        except Exception as exc:
            # SDK errors can contain server response text. Never persist or log that text.
            raise DeliveryError("remote_rejected", retryable=False) from exc

    def __call__(self, job: dict[str, Any]) -> None:
        path = f"/feedback/{job['feedback_id']}"
        if job["operation"] == "delete":
            try:
                self._request("DELETE", path)
            except DeliveryError as exc:
                if exc.code != "remote_not_found":
                    raise
            return
        payload = {"score": 1 if job["rating"] == "up" else 0,
                   "value": job["rating"], "comment": job["comment"]}
        try:
            # Explicit JSON null clears an earlier comment; SDK update_feedback omits None.
            self._request("PATCH", path, payload)
            return
        except DeliveryError as exc:
            if exc.code != "remote_not_found":
                raise
        try:
            self._request("POST", "/feedback", {
                **payload, "id": str(job["feedback_id"]), "run_id": str(job["trace_id"]),
                "trace_id": str(job["trace_id"]), "key": "user_rating",
                "feedback_source": {"type": "api", "metadata": {
                    "source": "wattweave_http_user_feedback", "initial_revision": job["revision"],
                }},
            })
        except DeliveryError as exc:
            if exc.code != "remote_conflict":
                raise
            self._request("PATCH", path, payload)

    def close(self) -> None:
        self.client.close()


class FeedbackSync:
    """One application-owned poller; database locking also supports multiple HTTP workers."""

    def __init__(self, store: Any, deliver: Deliver) -> None:
        self.store = store
        self.deliver = deliver
        self.task: asyncio.Task[None] | None = None
        self.stop = asyncio.Event()

    def start(self) -> None:
        self.task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while not self.stop.is_set():
            try:
                processed = await asyncio.to_thread(self.store.sync_feedback_once, self.deliver)
            except Exception:
                _LOG.warning("Feedback sync storage unavailable")
                processed = False
            if not processed:
                try:
                    await asyncio.wait_for(self.stop.wait(), timeout=1)
                except TimeoutError:
                    pass

    async def close(self) -> None:
        # Do not cancel an in-flight thread while it holds a DB lock or sends a write.
        self.stop.set()
        if self.task is not None:
            await self.task
        close = getattr(self.deliver, "close", None)
        if close is not None:
            close()
