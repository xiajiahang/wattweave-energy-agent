"""Transactional outbox and competing workers in a disposable schema."""
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.storage import PostgresThreadStore


@pytest.fixture
def store():
    url = os.environ.get("WATTWEAVE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Explicit test database required")
    schema = "feedback_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with ConnectionPool(make_conninfo(url, options=f"-csearch_path={schema}")) as pool:
            registry = PostgresThreadStore(pool)
            registry.setup()
            registry.register("u", "p", "t")
            registry.link_answer_run("t", {"a"}, str(uuid4()), "langsmith")
            yield registry
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_feedback_and_outbox_rollback_together(store, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("outbox insert rejected")

    monkeypatch.setattr(store, "enqueue_feedback", unavailable)
    with pytest.raises(RuntimeError):
        store.put_feedback("u", "t", "a", "up", None)
    assert store.feedback_for("u", "t") == []
    assert store.feedback_sync_status("u", "t", "a") is None


def test_restart_and_delete_keep_stable_id_and_no_comment(store):
    store.put_feedback("u", "t", "a", "down", "initial")
    first = store.feedback_sync_status("u", "t", "a")
    resumed = PostgresThreadStore(store.pool)
    resumed.setup()
    deliveries = []
    assert resumed.sync_feedback_once(deliveries.append)
    resumed.put_feedback("u", "t", "a", "up", None)
    assert resumed.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["comment"] is None and deliveries[-1]["rating"] == "up"
    assert resumed.feedback_sync_status("u", "t", "a")["revision"] == 2
    assert str(deliveries[-1]["feedback_id"]) == first["feedback_id"]
    resumed.delete_feedback("u", "t", "a")
    assert resumed.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["operation"] == "delete"
    assert resumed.feedback_for("u", "t") == []
    assert resumed.feedback_sync_status("other", "t", "a") is None


def test_workers_serialize_without_blocking_new_business_feedback(store):
    store.put_feedback("u", "t", "a", "down", "old")
    entered, release = threading.Event(), threading.Event()
    second = PostgresThreadStore(store.pool)

    def slow_delivery(job):
        entered.set()
        assert release.wait(5)

    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = executor.submit(store.sync_feedback_once, slow_delivery)
        try:
            assert entered.wait(5)
            assert not second.sync_feedback_once(lambda _: pytest.fail("duplicate worker"))
            executor.submit(second.put_feedback, "u", "t", "a", "up", None).result(timeout=2)
        finally:
            release.set()
        assert pending.result(timeout=5)
    assert store.feedback_sync_status("u", "t", "a")["state"] == "pending"
    deliveries = []
    assert second.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["rating"] == "up"
    assert store.feedback_sync_status("u", "t", "a")["state"] == "synced"


def test_delete_thread_preserves_remote_cleanup_task(store):
    store.put_feedback("u", "t", "a", "down", "private")
    assert store.begin_delete("u", "t")
    store.finish_delete("u", "t")
    deliveries = []
    assert store.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["operation"] == "delete" and deliveries[-1]["comment"] is None
    with store.pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM agent_message_feedback").fetchone()[0] == 0


def test_attempt_budget_persists_and_manual_retry_preserves_identity(store):
    from wattweave_energy_agent.server.feedback_sync import DeliveryError

    store.put_feedback("u", "t", "a", "up", None)
    identity = store.feedback_sync_status("u", "t", "a")["feedback_id"]

    def unavailable(job):
        raise DeliveryError("remote_unavailable", retryable=True)

    for count in range(1, 4):
        resumed = PostgresThreadStore(store.pool)
        with store.pool.connection() as conn:
            conn.execute("UPDATE agent_feedback_outbox SET next_attempt_at=now()")
        assert resumed.sync_feedback_once(unavailable)
        current = resumed.feedback_sync_status("u", "t", "a")
        assert current["attempts"] == count
    assert current["state"] == "failed"
    assert not resumed.sync_feedback_once(unavailable)
    assert resumed.retry_feedback_sync("u", "t", "a")
    assert resumed.feedback_sync_status("u", "t", "a")["feedback_id"] == identity
    assert resumed.sync_feedback_once(lambda job: None)
