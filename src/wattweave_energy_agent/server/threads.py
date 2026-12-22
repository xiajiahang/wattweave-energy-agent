"""Thread derivation, ownership validation, and the unit-test registry.

thread_id = ``plant:{plant_id}:user:{user_id}:s:{nonce}`` (spec §4.3). The
deterministic prefix keeps the existing cross-Plant isolation semantic
(switching Plants always opens a new thread); the nonce supports multiple
conversations per user+plant. Real HTTP sessions use PostgresThreadStore;
this in-process registry is only injected with a fake runner in tests.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

_NONCE_BYTES = 8  # secrets.token_urlsafe(8) per spec §4.3

_THREAD_RE = re.compile(
    r"^plant:(?P<plant_id>[^:]+):user:(?P<user_id>[^:]+):s:(?P<nonce>[^:]+)$"
)


def derive_thread_id(user_id: str, plant_id: str, nonce: str | None = None) -> str:
    nonce = nonce or secrets.token_urlsafe(_NONCE_BYTES)
    return f"plant:{plant_id}:user:{user_id}:s:{nonce}"


def parse_thread_id(thread_id: str) -> dict[str, str] | None:
    match = _THREAD_RE.match(thread_id)
    if match is None:
        return None
    return {"plant_id": match.group("plant_id"), "user_id": match.group("user_id")}


def thread_belongs_to(thread_id: str, user_id: str, plant_id: str) -> bool:
    parsed = parse_thread_id(thread_id)
    return parsed == {"plant_id": plant_id, "user_id": user_id}


def assert_thread_ownership(thread_id: str, user_id: str, plant_id: str) -> None:
    if not thread_belongs_to(thread_id, user_id, plant_id):
        raise HTTPException(status_code=404, detail="thread not found")


@dataclass(frozen=True)
class ThreadRecord:
    thread_id: str
    plant_id: str
    user_id: str
    created_at: str
    updated_at: str = ""
    title: str | None = None
    title_source: str | None = None
    title_status: str = "pending"
    title_input: str | None = None
    title_attempts: int = 0
    title_task_id: str | None = None
    deleting: bool = False


class ThreadRegistry:
    """In-process registry of conversations, keyed by user_id."""

    def __init__(self) -> None:
        self._by_user: dict[str, list[ThreadRecord]] = {}
        self._feedback: dict[tuple[str, str, str], dict[str, str | None]] = {}
        self._leases: dict[str, str] = {}
        self._feedback_outbox: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._feedback_sync_locks: dict[tuple[str, str, str], object] = {}
        self._answer_runs: dict[tuple[str, str], dict[str, str | None]] = {}

    def register(self, user_id: str, plant_id: str, thread_id: str) -> ThreadRecord:
        record = ThreadRecord(
            thread_id=thread_id,
            plant_id=plant_id,
            user_id=user_id,
            created_at=datetime.now(UTC).isoformat(),
            updated_at=datetime.now(UTC).isoformat(),
        )
        self._by_user.setdefault(user_id, []).insert(0, record)
        return record

    def list_for(self, user_id: str) -> list[ThreadRecord]:
        return list(self._by_user.get(user_id, []))

    def get(self, user_id: str, thread_id: str) -> ThreadRecord | None:
        return next((r for r in self.list_for(user_id) if r.thread_id == thread_id), None)

    def complete(self, thread_id: str) -> None:
        from dataclasses import replace

        for rows in self._by_user.values():
            for index, row in enumerate(rows):
                if row.thread_id == thread_id:
                    rows[index] = replace(row, updated_at=datetime.now(UTC).isoformat())
            rows.sort(key=lambda r: r.updated_at, reverse=True)

    def claim_title(self, thread_id: str, user_text: str,
                    task_id: str) -> tuple[int, str] | None:
        from dataclasses import replace

        from wattweave_energy_agent.server.titles import fallback_title

        for rows in self._by_user.values():
            for index, row in enumerate(rows):
                if row.thread_id != thread_id:
                    continue
                if (row.deleting or row.title_source in {"auto", "user"}
                        or row.title_status == "generating" or row.title_attempts >= 3):
                    return None
                title_input = row.title_input or user_text[:1000]
                attempt = row.title_attempts + 1
                rows[index] = replace(
                    row, title=row.title or fallback_title(title_input),
                    title_source=row.title_source or "fallback", title_input=title_input,
                    title_attempts=attempt, title_task_id=task_id, title_status="generating",
                )
                return attempt, title_input
        return None

    def finish_title(self, thread_id: str, task_id: str, title: str | None) -> None:
        from dataclasses import replace

        for rows in self._by_user.values():
            for index, row in enumerate(rows):
                if (row.thread_id == thread_id and row.title_task_id == task_id
                        and not row.deleting and row.title_source not in {"auto", "user"}):
                    rows[index] = replace(
                        row, title=title or row.title,
                        title_source="auto" if title else row.title_source,
                        title_status="done" if title else "fallback", title_task_id=None,
                    )

    def feedback_for(self, user_id: str, thread_id: str) -> list[dict[str, str | None]]:
        return [
            {"assistant_message_id": message_id, **value}
            for (owner, tid, message_id), value in self._feedback.items()
            if owner == user_id and tid == thread_id
        ]

    def put_feedback(self, user_id: str, thread_id: str, message_id: str,
                     rating: str, comment: str | None) -> None:
        self._feedback[(user_id, thread_id, message_id)] = {
            "rating": rating, "comment": comment,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._enqueue_feedback(user_id, thread_id, message_id, "upsert", rating, comment)

    def delete_feedback(self, user_id: str, thread_id: str, message_id: str) -> None:
        key = (user_id, thread_id, message_id)
        previous = self._feedback.pop(key, None)
        if previous is not None or key in self._feedback_outbox:
            self._enqueue_feedback(user_id, thread_id, message_id, "delete", None, None)

    def _enqueue_feedback(self, user_id: str, thread_id: str, answer_id: str,
                          operation: str, rating: str | None, comment: str | None) -> None:
        import time
        import uuid

        key = (user_id, thread_id, answer_id)
        old = self._feedback_outbox.get(key, {})
        reference = self.answer_run(user_id, thread_id, answer_id)
        trace_id = old.get("trace_id") or (reference or {}).get("trace_id")
        self._feedback_outbox[key] = {
            "feedback_id": old.get("feedback_id", str(uuid.uuid4())),
            "revision": old.get("revision", 0) + 1,
            "trace_id": trace_id, "operation": operation, "rating": rating, "comment": comment,
            "state": "pending" if trace_id else "unassociated", "attempts": 0,
            "last_error": None if trace_id else "trace_unassociated",
            "next_attempt_at": time.time(),
        }

    def feedback_sync_status(self, user_id: str, thread_id: str,
                             answer_id: str) -> dict[str, Any] | None:
        from wattweave_energy_agent.server.feedback_sync import public_status

        if self.get(user_id, thread_id) is None:
            return None
        job = self._feedback_outbox.get((user_id, thread_id, answer_id))
        return public_status(job) if job else None

    def retry_feedback_sync(self, user_id: str, thread_id: str, answer_id: str) -> bool:
        import time

        if self.get(user_id, thread_id) is None:
            return False
        job = self._feedback_outbox.get((user_id, thread_id, answer_id))
        if not job or job["state"] != "failed" or not job["trace_id"]:
            return False
        job.update(state="pending", attempts=0, last_error=None, next_attempt_at=time.time())
        return True

    def sync_feedback_once(self, deliver: object) -> bool:
        import threading
        import time
        from typing import cast

        from wattweave_energy_agent.server.feedback_sync import Deliver, attempt_delivery

        for key, job in list(self._feedback_outbox.items()):
            if job["state"] != "pending" or job["next_attempt_at"] > time.time():
                continue
            lock = self._feedback_sync_locks.setdefault(key, threading.Lock())
            with cast(threading.Lock, lock):
                current = self._feedback_outbox[key]
                if current is not job or current["state"] != "pending":
                    continue
                revision = job["revision"]
                result = attempt_delivery(dict(job), cast(Deliver, deliver))
                latest = self._feedback_outbox[key]
                if latest["revision"] == revision:
                    latest.update(result, next_attempt_at=time.time() + result["delay"])
                return True
        return False

    def link_answer_run(self, thread_id: str, answer_ids: set[str], run_id: str,
                        provider: str | None) -> None:
        for answer_id in answer_ids:
            self._answer_runs.setdefault((thread_id, answer_id), {
                "run_id": run_id, "provider": provider,
                "trace_id": run_id if provider == "langsmith" else None,
            })

    def answer_run(self, user_id: str, thread_id: str,
                   answer_id: str) -> dict[str, str | None] | None:
        if self.get(user_id, thread_id) is None:
            return None
        reference = self._answer_runs.get((thread_id, answer_id))
        return dict(reference) if reference else None

    def claim_run(self, thread_id: str, lease_id: str) -> bool:
        if thread_id in self._leases or any(
            r.thread_id == thread_id and r.deleting for rows in self._by_user.values() for r in rows
        ):
            return False
        self._leases[thread_id] = lease_id
        return True

    def renew_run(self, thread_id: str, lease_id: str) -> None:
        return None

    def release_run(self, thread_id: str, lease_id: str) -> None:
        if self._leases.get(thread_id) == lease_id:
            self._leases.pop(thread_id, None)

    def run_active(self, thread_id: str) -> bool:
        return thread_id in self._leases

    def begin_delete(self, user_id: str, thread_id: str) -> bool:
        from dataclasses import replace

        record = self.get(user_id, thread_id)
        if record is None or self.run_active(thread_id):
            return False
        rows = self._by_user[user_id]
        rows[rows.index(record)] = replace(record, deleting=True)
        return True

    def finish_delete(self, user_id: str, thread_id: str) -> None:
        for owner, tid, answer_id in list(self._feedback_outbox):
            if owner == user_id and tid == thread_id:
                self._enqueue_feedback(owner, tid, answer_id, "delete", None, None)
        self._by_user[user_id] = [r for r in self._by_user[user_id] if r.thread_id != thread_id]
        self._feedback = {k: v for k, v in self._feedback.items() if k[1] != thread_id}
        self._answer_runs = {k: v for k, v in self._answer_runs.items() if k[0] != thread_id}
        self._leases.pop(thread_id, None)
