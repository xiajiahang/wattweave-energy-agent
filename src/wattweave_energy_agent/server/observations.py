"""Application-owned observation persistence; checkpoint tables are untouched."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


class ObservationStore:
    """Postgres in production, isolated ephemeral storage for the fake server."""

    def __init__(self, pool: ConnectionPool[Any] | None = None) -> None:
        self.pool = pool
        self._turns: dict[str, dict[str, Any]] = {}
        self._calls: dict[str, dict[str, Any]] = {}

    def setup(self) -> None:
        if self.pool is None:
            return
        with self.pool.connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_observation_turns (
                    turn_id text PRIMARY KEY,
                    thread_id text NOT NULL REFERENCES agent_threads(thread_id) ON DELETE CASCADE,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    data jsonb NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS agent_observation_turns_thread
                ON agent_observation_turns(thread_id, created_at DESC, turn_id)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_model_observations (
                    model_call_id text PRIMARY KEY,
                    turn_id text NOT NULL
                        REFERENCES agent_observation_turns(turn_id) ON DELETE CASCADE,
                    data jsonb NOT NULL
                )
            """)

    def save_turn(self, thread_id: str, data: dict[str, Any]) -> None:
        if self.pool is None:
            self._turns[data["turn_id"]] = {**data, "thread_id": thread_id}
            return
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO agent_observation_turns(turn_id, thread_id, data)
                VALUES (%s, %s, %s) ON CONFLICT (turn_id) DO UPDATE SET data=EXCLUDED.data
            """,
                (data["turn_id"], thread_id, Jsonb(data)),
            )

    def save_call(self, turn_id: str, data: dict[str, Any]) -> None:
        if self.pool is None:
            self._calls[data["model_call_id"]] = {**data, "turn_id": turn_id}
            return
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO agent_model_observations(model_call_id, turn_id, data)
                VALUES (%s, %s, %s) ON CONFLICT (model_call_id) DO UPDATE SET data=EXCLUDED.data
            """,
                (data["model_call_id"], turn_id, Jsonb(data)),
            )

    def read(
        self, thread_id: str, limit: int, offset: int, turn_id: str | None = None
    ) -> list[dict[str, Any]]:
        if self.pool is None:
            turns = [
                t
                for t in reversed(list(self._turns.values()))
                if t["thread_id"] == thread_id and (turn_id is None or t["turn_id"] == turn_id)
            ]
            return [
                {**t, "calls": [c for c in self._calls.values() if c["turn_id"] == t["turn_id"]]}
                for t in turns[offset : offset + limit]
            ]
        with self.pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT turn_id, data FROM agent_observation_turns
                WHERE thread_id=%s AND (%s::text IS NULL OR turn_id=%s)
                ORDER BY created_at DESC, turn_id DESC LIMIT %s OFFSET %s
            """,
                (thread_id, turn_id, turn_id, limit, offset),
            ).fetchall()
            result = []
            for tid, data in rows:
                calls = conn.execute(
                    """
                    SELECT data FROM agent_model_observations WHERE turn_id=%s
                    ORDER BY data->>'started_at', model_call_id
                """,
                    (tid,),
                ).fetchall()
                result.append({**data, "calls": [row[0] for row in calls]})
            return result

    def delete_ephemeral(self, thread_id: str) -> None:
        """Fake server has no foreign keys; production deletion uses cascade."""
        ids = {tid for tid, t in self._turns.items() if t["thread_id"] == thread_id}
        self._turns = {tid: t for tid, t in self._turns.items() if tid not in ids}
        self._calls = {cid: c for cid, c in self._calls.items() if c["turn_id"] not in ids}
