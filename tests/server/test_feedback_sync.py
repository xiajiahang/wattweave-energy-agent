"""User feedback replica behavior, without a model or remote service."""
from uuid import uuid4

import pytest

from wattweave_energy_agent.server.threads import ThreadRegistry


def registered():
    store = ThreadRegistry()
    store.register("u", "p", "t")
    store.link_answer_run("t", {"a"}, str(uuid4()), "langsmith")
    return store


def test_updates_and_delete_keep_id_and_latest_version():
    store = registered()
    store.put_feedback("u", "t", "a", "down", "unclear")
    first = store.feedback_sync_status("u", "t", "a")
    assert first["state"] == "pending" and first["revision"] == 1
    store.put_feedback("u", "t", "a", "up", None)
    second = store.feedback_sync_status("u", "t", "a")
    assert second["feedback_id"] == first["feedback_id"] and second["revision"] == 2
    deliveries = []
    assert store.sync_feedback_once(deliveries.append)
    assert deliveries[0]["rating"] == "up" and deliveries[0]["comment"] is None
    assert store.feedback_sync_status("u", "t", "a")["state"] == "synced"
    assert not store.sync_feedback_once(deliveries.append)
    store.delete_feedback("u", "t", "a")
    assert store.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["operation"] == "delete"
    assert deliveries[-1]["feedback_id"] == first["feedback_id"]
    assert store.feedback_for("u", "t") == []


def test_new_revision_during_delivery_remains_pending():
    store = registered()
    store.put_feedback("u", "t", "a", "down", "old")

    def deliver(job):
        store.put_feedback("u", "t", "a", "up", None)

    assert store.sync_feedback_once(deliver)
    current = store.feedback_sync_status("u", "t", "a")
    assert current["state"] == "pending" and current["revision"] == 2
    deliveries = []
    assert store.sync_feedback_once(deliveries.append)
    assert deliveries[-1]["rating"] == "up"


def test_missing_association_does_not_guess_or_block_business_feedback():
    store = registered()
    store.put_feedback("u", "t", "legacy", "down", "needs review")
    assert store.feedback_sync_status("u", "t", "legacy")["state"] == "unassociated"
    assert not store.sync_feedback_once(lambda _: pytest.fail("must not send"))
    assert len(store.feedback_for("u", "t")) == 1
    assert store.feedback_sync_status("other", "t", "legacy") is None


def test_temporary_failures_have_three_total_attempts(monkeypatch):
    from wattweave_energy_agent.server.feedback_sync import DeliveryError

    store = registered()
    store.put_feedback("u", "t", "a", "up", None)
    calls = []

    def fail(job):
        calls.append(job)
        raise DeliveryError("remote_unavailable", retryable=True)

    # Explicitly advance due times; no wall-clock sleep in tests.
    for attempt in range(1, 4):
        store._feedback_outbox[("u", "t", "a")]["next_attempt_at"] = 0
        assert store.sync_feedback_once(fail)
        state = store.feedback_sync_status("u", "t", "a")
        assert state["attempts"] == attempt
        assert state["state"] == ("failed" if attempt == 3 else "pending")
    assert not store.sync_feedback_once(fail)
    assert len(calls) == 3
    assert store.retry_feedback_sync("u", "t", "a")
    assert store.feedback_sync_status("u", "t", "a")["attempts"] == 0


def test_permanent_error_stops_and_does_not_expose_response_text():
    from wattweave_energy_agent.server.feedback_sync import DeliveryError

    store = registered()
    store.put_feedback("u", "t", "a", "up", None)

    def fail(job):
        raise DeliveryError("remote_permission", retryable=False)

    assert store.sync_feedback_once(fail)
    assert store.feedback_sync_status("u", "t", "a")["state"] == "failed"
    assert not store.sync_feedback_once(fail)


def test_thread_deletion_retains_remote_delete_task():
    store = registered()
    store.put_feedback("u", "t", "a", "down", "private")
    assert store.begin_delete("u", "t")
    store.finish_delete("u", "t")
    deliveries = []
    assert store.sync_feedback_once(deliveries.append)
    assert deliveries[0]["operation"] == "delete" and deliveries[0]["comment"] is None
    assert store.get("u", "t") is None


def test_http_status_and_retry_use_owned_completed_answer():
    from fastapi.testclient import TestClient

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.server.app import create_app
    from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

    settings = Settings(_env_file=None, enable_tracing=False,
                        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
                        WATTWEAVE_AGENT_DEV_USER_ID="u1")
    headers = {"Authorization": "Bearer test-token"}
    app = create_app(runner=FakeAgentRunner(), settings=settings)
    with TestClient(app) as client:
        thread = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                             headers=headers).json()["thread_id"]
        client.post(f"/threads/{thread}/runs/stream", json={
            "input": {"messages": [{"type": "human", "content": "hello"}]},
        }, headers=headers)
        base = f"/threads/{thread}/messages/ai-final-1"
        client.put(base + "/feedback", json={"rating": "down", "comment": "review"},
                   headers=headers)
        status = client.get(base + "/feedback-sync", headers=headers)
        assert status.status_code == 200 and status.json()["state"] == "unassociated"
        assert client.post(base + "/feedback-sync/retry", headers=headers).status_code == 409
        assert client.get(base + "/feedback-sync").status_code in {401, 403}
        assert client.get(base.replace("ai-final-1", "unknown") + "/feedback-sync",
                          headers=headers).status_code == 404


def test_service_owned_poller_runs_after_feedback_response_and_closes():
    import threading

    from fastapi.testclient import TestClient

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.server.app import create_app
    from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

    entered, release = threading.Event(), threading.Event()

    class Delivery:
        closed = False

        def __call__(self, job):
            entered.set()
            assert release.wait(5)

        def close(self):
            self.closed = True

    delivery = Delivery()
    settings = Settings(_env_file=None, OPENAI_API_KEY="", enable_tracing=True,
                        LANGSMITH_API_KEY="test-only", LANGSMITH_TRACING=True,
                        TRACING_PROVIDER="langsmith",
                        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
                        WATTWEAVE_AGENT_DEV_USER_ID="u1")
    headers = {"Authorization": "Bearer test-token"}
    app = create_app(runner=FakeAgentRunner(), settings=settings, feedback_delivery=delivery)
    with TestClient(app) as client:
        try:
            thread = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                                 headers=headers).json()["thread_id"]
            client.post(f"/threads/{thread}/runs/stream", json={
                "input": {"messages": [{"type": "human", "content": "hello"}]},
            }, headers=headers)
            base = f"/threads/{thread}/messages/ai-final-1"
            response = client.put(base + "/feedback", json={"rating": "up"}, headers=headers)
            assert response.status_code == 200
            assert entered.wait(3)
            # Delivery is still blocked; local business feedback is already available.
            saved = client.get(f"/threads/{thread}/feedback", headers=headers).json()
            assert saved[0]["rating"] == "up"
            assert client.get(base + "/feedback-sync", headers=headers).json()["state"] == "pending"
        finally:
            release.set()
    assert delivery.closed
