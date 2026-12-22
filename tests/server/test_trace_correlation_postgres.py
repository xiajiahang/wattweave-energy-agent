"""Durable trace references use an isolated test schema, never production tables."""
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.storage import PostgresThreadStore


@pytest.mark.skipif(not os.environ.get("WATTWEAVE_TEST_DATABASE_URL"),
                    reason="Explicit test database required")
def test_associations_survive_restart_preserve_owner_and_cascade_delete():
    url = os.environ["WATTWEAVE_TEST_DATABASE_URL"]
    schema = "trace_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with ConnectionPool(make_conninfo(url, options=f"-csearch_path={schema}")) as pool:
            store = PostgresThreadStore(pool)
            store.setup()
            store.register("u", "p", "t")
            first, second = str(uuid4()), str(uuid4())
            store.link_answer_run("t", {"a"}, first, "langsmith")
            store.link_answer_run("t", {"b"}, second, None)
            store = PostgresThreadStore(pool)
            store.setup()
            store.link_answer_run("t", {"a"}, second, "langsmith")
            assert store.answer_run("u", "t", "a") == {
                "run_id": first, "provider": "langsmith", "trace_id": first,
            }
            assert store.answer_run("other", "t", "a") is None
            assert store.answer_run("u", "t", "missing") is None
            assert store.answer_run("u", "t", "b")["trace_id"] is None
            assert store.begin_delete("u", "t")
            store.finish_delete("u", "t")
            with pool.connection() as conn:
                assert conn.execute("SELECT count(*) FROM agent_answer_runs").fetchone()[0] == 0
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
