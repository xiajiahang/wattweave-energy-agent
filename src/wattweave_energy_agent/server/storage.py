"""PostgreSQL-owned chat directory and per-answer feedback.

Checkpoint tables remain exclusively owned by LangGraph. This schema contains
only application metadata and can be rebuilt independently of graph state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.feedback_outbox import PostgresFeedbackOutbox


@dataclass(frozen=True)
class StoredThread:
    thread_id: str
    plant_id: str
    user_id: str
    created_at: str
    updated_at: str
    title: str | None
    title_source: str | None
    title_status: str
    deleting: bool = False


class PostgresThreadStore(PostgresFeedbackOutbox):
    """Synchronous directory operations used by HTTP handlers and stream cleanup."""

    def __init__(self, pool: ConnectionPool[Any]) -> None:
        self.pool = pool

    def setup(self) -> None:
        with self.pool.connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_schema_version (
                    version integer PRIMARY KEY
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_threads (
                    thread_id text PRIMARY KEY,
                    user_id text NOT NULL,
                    plant_id text NOT NULL,
                    title text,
                    title_source text,
                    title_status text NOT NULL DEFAULT 'pending',
                    created_at timestamptz NOT NULL DEFAULT now(),
                    updated_at timestamptz NOT NULL DEFAULT now()
                )
            """)
            conn.execute(
                "ALTER TABLE agent_threads ADD COLUMN IF NOT EXISTS "
                "deleting boolean NOT NULL DEFAULT false"
            )
            conn.execute("ALTER TABLE agent_threads ADD COLUMN IF NOT EXISTS title_input text")
            conn.execute("ALTER TABLE agent_threads ADD COLUMN IF NOT EXISTS "
                         "title_attempts integer NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE agent_threads ADD COLUMN IF NOT EXISTS title_task_id text")
            conn.execute("""
                CREATE INDEX IF NOT EXISTS agent_threads_owner_recent
                ON agent_threads (user_id, updated_at DESC)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_message_feedback (
                    thread_id text NOT NULL REFERENCES agent_threads(thread_id) ON DELETE CASCADE,
                    assistant_message_id text NOT NULL,
                    user_id text NOT NULL,
                    rating text NOT NULL CHECK (rating IN ('up', 'down')),
                    comment text,
                    updated_at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (thread_id, assistant_message_id, user_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_answer_runs (
                    thread_id text NOT NULL REFERENCES agent_threads(thread_id) ON DELETE CASCADE,
                    answer_id text NOT NULL,
                    run_id uuid NOT NULL,
                    trace_provider text,
                    PRIMARY KEY (thread_id, answer_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_run_leases (
                    thread_id text PRIMARY KEY
                        REFERENCES agent_threads(thread_id) ON DELETE CASCADE,
                    lease_id text NOT NULL,
                    expires_at timestamptz NOT NULL
                )
            """)
            self.setup_feedback_outbox(conn)
            row = conn.execute("SELECT version FROM agent_schema_version").fetchone()
            if row is None:
                conn.execute("INSERT INTO agent_schema_version(version) VALUES (1)")
            elif row[0] != 1:
                raise RuntimeError("Unsupported agent database schema version")
            conn.execute("""
                UPDATE agent_threads SET title_status='fallback', title_task_id=NULL
                WHERE title_status='generating'
            """)

    @staticmethod
    def _thread(row: dict[str, Any]) -> StoredThread:
        return StoredThread(
            thread_id=row["thread_id"],
            plant_id=row["plant_id"],
            user_id=row["user_id"],
            created_at=row["created_at"].isoformat(),
            updated_at=row["updated_at"].isoformat(),
            title=row["title"],
            title_source=row["title_source"],
            title_status=row["title_status"],
            deleting=row["deleting"],
        )

    def register(self, user_id: str, plant_id: str, thread_id: str) -> StoredThread:
        with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                INSERT INTO agent_threads(thread_id, user_id, plant_id)
                VALUES (%s, %s, %s) RETURNING *
            """, (thread_id, user_id, plant_id))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError("Thread insert did not return a row")
            return self._thread(row)

    def get(self, user_id: str, thread_id: str) -> StoredThread | None:
        with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM agent_threads WHERE user_id=%s AND thread_id=%s",
                        (user_id, thread_id))
            row = cur.fetchone()
            return self._thread(row) if row else None

    def list_for(self, user_id: str) -> list[StoredThread]:
        with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT * FROM agent_threads WHERE user_id=%s AND NOT deleting "
                "ORDER BY updated_at DESC",
                (user_id,),
            )
            return [self._thread(row) for row in cur.fetchall()]

    def complete(self, thread_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("UPDATE agent_threads SET updated_at=now() WHERE thread_id=%s",
                         (thread_id,))

    def claim_title(self, thread_id: str, user_text: str,
                    task_id: str) -> tuple[int, str] | None:
        from wattweave_energy_agent.server.titles import fallback_title

        with self.pool.connection() as conn:
            row = conn.execute("""
                UPDATE agent_threads SET
                    title_input=COALESCE(title_input, %s),
                    title=COALESCE(title, %s),
                    title_source=COALESCE(title_source, 'fallback'),
                    title_status='generating', title_task_id=%s,
                    title_attempts=title_attempts+1
                WHERE thread_id=%s AND NOT deleting
                  AND COALESCE(title_source, 'fallback') NOT IN ('auto', 'user')
                  AND title_status IN ('pending', 'fallback') AND title_attempts < 3
                RETURNING title_attempts, title_input
            """, (user_text[:1000], fallback_title(user_text), task_id, thread_id)).fetchone()
            return (row[0], row[1]) if row else None

    def finish_title(self, thread_id: str, task_id: str, title: str | None) -> None:
        with self.pool.connection() as conn:
            conn.execute("""
                UPDATE agent_threads SET title=COALESCE(%s, title),
                    title_source=CASE WHEN %s::text IS NOT NULL THEN 'auto' ELSE title_source END,
                    title_status=%s, title_task_id=NULL
                WHERE thread_id=%s AND title_task_id=%s AND NOT deleting
                  AND COALESCE(title_source, 'fallback') NOT IN ('auto', 'user')
            """, (title, title, 'done' if title else 'fallback', thread_id, task_id))

    def feedback_for(self, user_id: str, thread_id: str) -> list[dict[str, Any]]:
        with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT assistant_message_id, rating, comment, updated_at
                FROM agent_message_feedback WHERE user_id=%s AND thread_id=%s
            """, (user_id, thread_id))
            return [
                {**row, "updated_at": row["updated_at"].isoformat()}
                for row in cur.fetchall()
            ]

    def put_feedback(self, user_id: str, thread_id: str, message_id: str,
                     rating: str, comment: str | None) -> None:
        with self.pool.connection() as conn:
            conn.execute("""
                INSERT INTO agent_message_feedback
                    (thread_id, assistant_message_id, user_id, rating, comment)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (thread_id, assistant_message_id, user_id)
                DO UPDATE SET rating=EXCLUDED.rating, comment=EXCLUDED.comment,
                              updated_at=now()
            """, (thread_id, message_id, user_id, rating, comment))
            self.enqueue_feedback(conn, user_id, thread_id, message_id, "upsert", rating, comment)

    def delete_feedback(self, user_id: str, thread_id: str, message_id: str) -> None:
        with self.pool.connection() as conn:
            deleted = conn.execute("""
                DELETE FROM agent_message_feedback
                WHERE user_id=%s AND thread_id=%s AND assistant_message_id=%s
                RETURNING assistant_message_id
            """, (user_id, thread_id, message_id)).fetchone()
            existing = conn.execute("""
                SELECT 1 FROM agent_feedback_outbox
                WHERE user_id=%s AND thread_id=%s AND answer_id=%s
            """, (user_id, thread_id, message_id)).fetchone()
            if deleted or existing:
                self.enqueue_feedback(conn, user_id, thread_id, message_id, "delete", None, None)

    def link_answer_run(self, thread_id: str, answer_ids: set[str], run_id: str,
                        provider: str | None) -> None:
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO agent_answer_runs (thread_id, answer_id, run_id, trace_provider)
                VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING
            """, [(thread_id, answer_id, run_id, provider) for answer_id in sorted(answer_ids)])

    def answer_run(self, user_id: str, thread_id: str,
                   answer_id: str) -> dict[str, str | None] | None:
        with self.pool.connection() as conn:
            row = conn.execute("""
                SELECT r.run_id, r.trace_provider FROM agent_answer_runs r
                JOIN agent_threads t USING (thread_id)
                WHERE t.user_id=%s AND r.thread_id=%s AND r.answer_id=%s
            """, (user_id, thread_id, answer_id)).fetchone()
            if row is None:
                return None
            run_id, provider = str(row[0]), row[1]
            return {"run_id": run_id, "provider": provider,
                    "trace_id": run_id if provider == "langsmith" else None}

    def claim_run(self, thread_id: str, lease_id: str) -> bool:
        with self.pool.connection() as conn:
            record = conn.execute(
                "SELECT deleting FROM agent_threads WHERE thread_id=%s FOR UPDATE", (thread_id,)
            ).fetchone()
            if record is None or record[0]:
                return False
            row = conn.execute("""
                INSERT INTO agent_run_leases(thread_id, lease_id, expires_at)
                VALUES (%s, %s, now() + interval '90 seconds')
                ON CONFLICT (thread_id) DO UPDATE
                    SET lease_id=EXCLUDED.lease_id, expires_at=EXCLUDED.expires_at
                WHERE agent_run_leases.expires_at < now()
                RETURNING thread_id
            """, (thread_id, lease_id)).fetchone()
            return row is not None

    def renew_run(self, thread_id: str, lease_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("""
                UPDATE agent_run_leases SET expires_at=now() + interval '90 seconds'
                WHERE thread_id=%s AND lease_id=%s
            """, (thread_id, lease_id))

    def release_run(self, thread_id: str, lease_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM agent_run_leases WHERE thread_id=%s AND lease_id=%s",
                         (thread_id, lease_id))

    def run_active(self, thread_id: str) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute("""
                SELECT 1 FROM agent_run_leases
                WHERE thread_id=%s AND expires_at > now()
            """, (thread_id,)).fetchone()
            return row is not None

    def begin_delete(self, user_id: str, thread_id: str) -> bool:
        """Lock against run admission; keep a durable tombstone until cleanup succeeds."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT thread_id FROM agent_threads WHERE user_id=%s AND thread_id=%s FOR UPDATE",
                (user_id, thread_id),
            ).fetchone()
            if row is None:
                return False
            active = conn.execute(
                "SELECT 1 FROM agent_run_leases WHERE thread_id=%s AND expires_at > now()",
                (thread_id,),
            ).fetchone()
            if active:
                return False
            conn.execute("UPDATE agent_threads SET deleting=true WHERE thread_id=%s", (thread_id,))
            return True

    def finish_delete(self, user_id: str, thread_id: str) -> None:
        with self.pool.connection() as conn:
            # Keep only a remote-delete tombstone; local rating/comment disappear atomically.
            conn.execute("""
                UPDATE agent_feedback_outbox o SET operation='delete',rating=NULL,comment=NULL,
                    revision=revision+1,attempts=0,last_error=NULL,next_attempt_at=now(),
                    state=CASE WHEN trace_id IS NULL THEN 'unassociated' ELSE 'pending' END
                WHERE o.user_id=%s AND o.thread_id=%s AND EXISTS (
                    SELECT 1 FROM agent_threads t WHERE t.thread_id=o.thread_id
                        AND t.user_id=o.user_id AND t.deleting
                )
            """, (user_id, thread_id))
            conn.execute(
                "DELETE FROM agent_threads WHERE user_id=%s AND thread_id=%s AND deleting",
                (user_id, thread_id),
            )
