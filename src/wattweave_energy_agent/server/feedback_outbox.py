"""PostgreSQL user-rating outbox; writes share the business feedback transaction."""
from __future__ import annotations

import uuid
from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.feedback_sync import Deliver, attempt_delivery, public_status


class PostgresFeedbackOutbox:
    pool: ConnectionPool[Any]

    @staticmethod
    def setup_feedback_outbox(conn: Connection[Any]) -> None:
        # No FK: deletion tasks must survive conversation cascade deletion.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_feedback_outbox (
                user_id text NOT NULL,
                thread_id text NOT NULL,
                answer_id text NOT NULL,
                feedback_id uuid NOT NULL UNIQUE,
                trace_id uuid,
                revision bigint NOT NULL DEFAULT 1,
                operation text NOT NULL CHECK (operation IN ('upsert', 'delete')),
                rating text CHECK (rating IN ('up', 'down')),
                comment text,
                state text NOT NULL CHECK (state IN ('pending','synced','failed','unassociated')),
                attempts integer NOT NULL DEFAULT 0,
                last_error text,
                next_attempt_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (user_id, thread_id, answer_id)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS agent_feedback_outbox_due
            ON agent_feedback_outbox (next_attempt_at) WHERE state='pending'
        """)

    @staticmethod
    def enqueue_feedback(conn: Connection[Any], user_id: str, thread_id: str, answer_id: str,
                         operation: str, rating: str | None, comment: str | None) -> None:
        conn.execute("""
            INSERT INTO agent_feedback_outbox
                (user_id,thread_id,answer_id,feedback_id,trace_id,operation,rating,comment,
                 state,last_error)
            SELECT %s,%s,%s,%s,r.run_id,%s,%s,%s,
                CASE WHEN r.run_id IS NULL THEN 'unassociated' ELSE 'pending' END,
                CASE WHEN r.run_id IS NULL THEN 'trace_unassociated' ELSE NULL END
            FROM (SELECT 1) seed LEFT JOIN agent_answer_runs r
                ON r.thread_id=%s AND r.answer_id=%s AND r.trace_provider='langsmith'
            ON CONFLICT (user_id,thread_id,answer_id) DO UPDATE SET
                revision=agent_feedback_outbox.revision+1,
                trace_id=COALESCE(EXCLUDED.trace_id,agent_feedback_outbox.trace_id),
                operation=EXCLUDED.operation,rating=EXCLUDED.rating,comment=EXCLUDED.comment,
                state=CASE WHEN COALESCE(EXCLUDED.trace_id,agent_feedback_outbox.trace_id)
                           IS NULL THEN 'unassociated' ELSE 'pending' END,
                attempts=0,
                last_error=CASE WHEN COALESCE(EXCLUDED.trace_id,agent_feedback_outbox.trace_id)
                               IS NULL THEN 'trace_unassociated' ELSE NULL END,
                next_attempt_at=now()
        """, (user_id, thread_id, answer_id, uuid.uuid4(), operation, rating, comment,
              thread_id, answer_id))

    def feedback_sync_status(self, user_id: str, thread_id: str,
                             answer_id: str) -> dict[str, Any] | None:
        with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT o.* FROM agent_feedback_outbox o JOIN agent_threads t USING (thread_id)
                WHERE o.user_id=%s AND t.user_id=%s AND o.thread_id=%s AND o.answer_id=%s
            """, (user_id, user_id, thread_id, answer_id))
            row = cur.fetchone()
            return public_status(row) if row else None

    def retry_feedback_sync(self, user_id: str, thread_id: str, answer_id: str) -> bool:
        with self.pool.connection() as conn:
            result = conn.execute("""
                UPDATE agent_feedback_outbox o SET state='pending',attempts=0,
                    last_error=NULL,next_attempt_at=now()
                FROM agent_threads t WHERE t.thread_id=o.thread_id AND t.user_id=%s
                    AND o.user_id=%s AND o.thread_id=%s AND o.answer_id=%s
                    AND o.state='failed' AND o.trace_id IS NOT NULL AND NOT t.deleting
                RETURNING o.feedback_id
            """, (user_id, user_id, thread_id, answer_id))
            return result.fetchone() is not None

    def sync_feedback_once(self, deliver: Deliver) -> bool:
        with self.pool.connection() as conn:
            candidates = conn.execute("""
                SELECT feedback_id FROM agent_feedback_outbox
                WHERE state='pending' AND next_attempt_at <= now()
                ORDER BY next_attempt_at,feedback_id LIMIT 20
            """).fetchall()
        for candidate in candidates:
            with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
                # Only workers acquire this lock. User updates remain independent of network IO.
                locked = conn.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                    (str(candidate[0]),),
                ).fetchone()
                if not locked or not locked[0]:
                    continue
                cur.execute("""
                    SELECT * FROM agent_feedback_outbox WHERE feedback_id=%s
                        AND state='pending' AND next_attempt_at <= now() AND trace_id IS NOT NULL
                """, (candidate[0],))
                job = cur.fetchone()
                if not job:
                    continue
                result = attempt_delivery(job, deliver)
                cur.execute("""
                    UPDATE agent_feedback_outbox SET state=%s,attempts=%s,last_error=%s,
                        next_attempt_at=now() + (%s * interval '1 second')
                    WHERE feedback_id=%s AND revision=%s
                """, (result["state"], result["attempts"], result["last_error"], result["delay"],
                      job["feedback_id"], job["revision"]))
                return True
        return False
