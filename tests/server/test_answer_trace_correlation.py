"""Answer references must identify their own server-owned graph root."""
import json
from uuid import UUID

from fastapi.testclient import TestClient

from tests.server.test_trace_scope import ScopeRunner
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app

AUTH = {"Authorization": "Bearer test-token"}


def test_two_turns_keep_distinct_server_owned_trace_references():
    runner = ScopeRunner()
    settings = Settings(
        _env_file=None,
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 -- test authentication

        WATTWEAVE_AGENT_DEV_USER_ID="u1",
        enable_tracing=True,
        LANGSMITH_TRACING=True,
        LANGSMITH_API_KEY="test-only",
        TRACING_PROVIDER="langsmith",
    )
    with TestClient(create_app(runner=runner, settings=settings)) as client:
        thread = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                             headers=AUTH).json()["thread_id"]
        roots = []
        for turn in (1, 2):
            response = client.post(f"/threads/{thread}/runs/stream", json={
                "input": {"messages": [{"type": "human", "content": "hello"}]},
                "config": {"run_id": "forged", "metadata": {"trace_id": "forged"}},
            }, headers=AUTH)
            metadata = json.loads(response.text.split("data: ", 1)[1].split("\n", 1)[0])
            root = str(UUID(metadata["run_id"]))
            assert str(runner.seen_config["run_id"]) == root
            roots.append(root)
            assert client.get(f"/threads/{thread}/messages/ai-final-{turn}/trace",
                              headers=AUTH).json() == {
                "run_id": root, "provider": "langsmith", "trace_id": root,
            }
        assert roots[0] != roots[1]
        # Later values include history; the first answer must retain its original trace.
        assert client.get(f"/threads/{thread}/messages/ai-final-1/trace",
                          headers=AUTH).json()["trace_id"] == roots[0]
        assert client.get(f"/threads/{thread}/messages/unknown/trace",
                          headers=AUTH).status_code == 404
        forged = thread.replace(":user:u1:", ":user:other:")
        assert client.get(f"/threads/{forged}/messages/ai-final-1/trace",
                          headers=AUTH).status_code == 404


def test_disabled_tracing_does_not_claim_remote_trace():
    settings = Settings(_env_file=None, enable_tracing=False,
                        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 -- test authentication
 WATTWEAVE_AGENT_DEV_USER_ID="u1")
    with TestClient(create_app(runner=ScopeRunner(), settings=settings)) as client:
        thread = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                             headers=AUTH).json()["thread_id"]
        client.post(f"/threads/{thread}/runs/stream", json={
            "input": {"messages": [{"type": "human", "content": "hello"}]},
        }, headers=AUTH)
        ref = client.get(f"/threads/{thread}/messages/ai-final-1/trace", headers=AUTH)
        assert ref.status_code == 200
        assert UUID(ref.json()["run_id"])
        assert ref.json()["provider"] is None and ref.json()["trace_id"] is None


def test_current_aliases_exclude_history_and_include_presentation_anchor():
    from wattweave_energy_agent.presentation.storage import stable_id
    from wattweave_energy_agent.server.trace_correlation import current_answer_ids

    assert current_answer_ids({"messages": [
        {"type": "human", "id": "old-human"}, {"type": "ai", "id": "old-ai"},
        {"type": "human", "id": "new-human"}, {"type": "ai", "id": "new-ai"},
    ]}) == {"new-ai", stable_id("answer", "new-human")}
    assert current_answer_ids({"messages": [{"type": "ai", "id": "unattributed"}]}) == set()


def test_association_failure_does_not_fail_chat_or_leave_lease(monkeypatch):
    settings = Settings(_env_file=None, enable_tracing=False,
                        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 -- test authentication
 WATTWEAVE_AGENT_DEV_USER_ID="u1")
    app = create_app(runner=ScopeRunner(), settings=settings)
    with TestClient(app) as client:
        thread = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                             headers=AUTH).json()["thread_id"]

        def unavailable(*args):
            raise RuntimeError("storage unavailable")

        monkeypatch.setattr(app.state.thread_registry, "link_answer_run", unavailable)
        response = client.post(f"/threads/{thread}/runs/stream", json={
            "input": {"messages": [{"type": "human", "content": "hello"}]},
            "stream_mode": ["messages"],
        }, headers=AUTH)
        assert "event: end" in response.text and "event: error" not in response.text
        assert not app.state.thread_registry.run_active(thread)
        assert client.put(f"/threads/{thread}/messages/ai-final-1/feedback",
                          json={"rating": "up"}, headers=AUTH).status_code == 200
        assert client.get(f"/threads/{thread}/messages/ai-final-1/trace",
                          headers=AUTH).status_code == 404


async def test_sse_id_matches_actual_langchain_callback_root():
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.runnables import RunnableLambda

    from wattweave_energy_agent.server.runs import run_events

    roots = []

    class CaptureRoot(BaseCallbackHandler):
        def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, **kwargs):
            if parent_run_id is None:
                roots.append(run_id)

    class RunnableRunner:
        async def astream(self, payload, *, context, config, stream_mode):
            graph = RunnableLambda(lambda data: {"messages": [
                *data["messages"], AIMessage(content="hello", id="answer"),
            ]})
            async for value in graph.astream(payload, config=config):
                yield "values", value

    original = {"callbacks": [CaptureRoot()]}
    events = [event async for event in run_events(
        RunnableRunner(), {"messages": [HumanMessage(content="hello")]},
        context=None, run_config=original,
    )]
    assert roots == [UUID(events[0][1]["run_id"])]
    assert "run_id" not in original
