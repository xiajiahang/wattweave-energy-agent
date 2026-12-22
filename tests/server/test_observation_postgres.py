"""Observation roundtrip in a disposable PostgreSQL schema, including cascades."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.observations import ObservationStore
from wattweave_energy_agent.server.storage import PostgresThreadStore


@pytest.mark.skipif(
    not os.environ.get("WATTWEAVE_TEST_DATABASE_URL"), reason="Explicit test database required"
)
def test_observations_survive_store_restart_and_thread_delete_cascades():
    url = os.environ["WATTWEAVE_TEST_DATABASE_URL"]
    schema = "observation_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(url, options=f"-csearch_path={schema}")
    try:
        with ConnectionPool(scoped) as pool:
            threads = PostgresThreadStore(pool)
            threads.setup()
            threads.register("u", "p", "chat")
            store = ObservationStore(pool)
            store.setup()
            store.save_turn("chat", {"turn_id": "t", "status": "running"})
            store.save_call(
                "t",
                {
                    "model_call_id": "c",
                    "started_at": "2026-10-05T00:00:00Z",
                    "usage": {"input_tokens": 7},
                },
            )
            store.save_call(
                "t",
                {
                    "model_call_id": "c",
                    "started_at": "2026-10-05T00:00:00Z",
                    "usage": {"input_tokens": 10},
                },
            )
            store.save_turn("chat", {"turn_id": "t", "status": "completed"})
        with ConnectionPool(scoped) as pool:
            store = ObservationStore(pool)
            rows = store.read("chat", 10, 0)
            assert len(rows) == 1
            assert rows[0]["status"] == "completed"
            assert len(rows[0]["calls"]) == 1
            assert rows[0]["calls"][0]["usage"]["input_tokens"] == 10
            assert store.read("other", 10, 0) == []
            assert store.read("chat", 10, 1) == []
            threads = PostgresThreadStore(pool)
            assert threads.begin_delete("u", "chat")
            threads.finish_delete("u", "chat")
            assert store.read("chat", 10, 0) == []
            with pool.connection() as conn:
                assert (
                    conn.execute("SELECT count(*) FROM agent_model_observations").fetchone()[0] == 0
                )
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
