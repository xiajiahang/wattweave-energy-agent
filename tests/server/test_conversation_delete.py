"""Owned deletion blocks writes until cleanup succeeds and can be retried."""

from fastapi.testclient import TestClient
from langgraph.store.memory import InMemoryStore

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

AUTH = {"Authorization": "Bearer test-token"}


def test_delete_is_owned_and_cleans_only_one_chat() -> None:
    runner = FakeAgentRunner()
    app = create_app(
        runner=runner,
        settings=Settings(
            _env_file=None,
            WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
            WATTWEAVE_AGENT_DEV_USER_ID="u1",
        ),
    )
    store = InMemoryStore()
    app.state.artifact_store = store
    with TestClient(app) as client:
        ids = [
            client.post(
                "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
            ).json()["thread_id"]
            for _ in range(2)
        ]
        for tid in ids:
            ctx = AgentRuntimeContext("u1", "plant_demo", "Asia/Shanghai", conversation_id=tid)
            store.put(artifact_namespace(ctx), "/artifacts/a.txt", {"content": tid})
        assert client.delete("/threads/forged", headers=AUTH).status_code == 404
        app.state.thread_registry.claim_run(ids[0], "active")
        assert client.delete(f"/threads/{ids[0]}", headers=AUTH).status_code == 409
        app.state.thread_registry.release_run(ids[0], "active")
        assert client.delete(f"/threads/{ids[0]}", headers=AUTH).status_code == 200
        assert client.get(f"/threads/{ids[0]}/state", headers=AUTH).status_code == 404
        for i, tid in enumerate(ids):
            ctx = AgentRuntimeContext("u1", "plant_demo", "Asia/Shanghai", conversation_id=tid)
            assert bool(store.search(artifact_namespace(ctx))) == (i == 1)


def test_failed_cleanup_keeps_tombstone_and_retry_completes(monkeypatch) -> None:
    app = create_app(
        runner=FakeAgentRunner(),
        settings=Settings(
            _env_file=None,
            WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
            WATTWEAVE_AGENT_DEV_USER_ID="u1",
        ),
    )
    app.state.artifact_store = InMemoryStore()
    with TestClient(app) as client:
        tid = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
        ).json()["thread_id"]

        async def fail(*args):
            raise RuntimeError("database unavailable")

        with monkeypatch.context() as patch:
            patch.setattr("wattweave_energy_agent.artifacts.delete_conversation_artifacts", fail)
            assert client.delete(f"/threads/{tid}", headers=AUTH).status_code == 503
        assert client.get(f"/threads/{tid}/state", headers=AUTH).status_code == 410
        assert (
            client.post(f"/threads/{tid}/runs/stream", json={"input": {}}, headers=AUTH).status_code
            == 410
        )
        assert not app.state.thread_registry.claim_run(tid, "new")
        assert client.delete(f"/threads/{tid}", headers=AUTH).status_code == 200
