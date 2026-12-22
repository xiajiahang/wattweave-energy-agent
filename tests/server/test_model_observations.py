"""Owned, bounded observation API and turn persistence in the HTTP path."""

from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, LLMResult

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

AUTH = {"Authorization": "Bearer dev-token"}


class ObservedRunner(FakeAgentRunner):
    async def astream(self, payload: dict[str, Any], **kwargs: Any):
        run = uuid4()
        for callback in kwargs["config"].get("callbacks", []):
            callback.on_chat_model_start(
                {},
                [[HumanMessage(content="hello")]],
                run_id=run,
                invocation_params={"model": "gpt-6-sol"},
            )
            callback.on_llm_new_token(
                "hello",
                run_id=run,
                chunk=ChatGenerationChunk(message=AIMessageChunk(content="hello")),
            )
            callback.on_llm_end(
                LLMResult(
                    generations=[
                        [
                            ChatGeneration(
                                message=AIMessage(
                                    content="hello",
                                    usage_metadata={
                                        "input_tokens": 10,
                                        "output_tokens": 2,
                                        "total_tokens": 12,
                                    },
                                )
                            )
                        ]
                    ]
                ),
                run_id=run,
            )
        async for event in super().astream(payload, **kwargs):
            yield event


def test_enabled_records_turn_and_disabled_hides_history():
    settings = Settings(_env_file=None, WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True)
    app = create_app(runner=ObservedRunner(), settings=settings)
    with TestClient(app) as client:
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
        ).json()["thread_id"]
        result = client.post(
            f"/threads/{thread}/runs/stream",
            json={"input": {"messages": [{"type": "human", "content": "hello"}]}},
            headers=AUTH,
        )
        assert result.status_code == 200
        data = client.get(f"/threads/{thread}/model-observations", headers=AUTH).json()
        assert data["enabled"] is True
        assert data["turns"][0]["calls"][0]["usage"]["input_tokens"] == 10
        assert data["turns"][0]["turn_first_answer_ms"] is not None
        assert (
            client.get(f"/threads/{thread}/model-observations?limit=101", headers=AUTH).status_code
            == 422
        )
        assert client.get("/threads/missing/model-observations", headers=AUTH).status_code == 404
        assert client.get(f"/threads/{thread}/model-observations").status_code == 401
        settings.model_observation_enabled = False
        assert (
            client.get(f"/threads/{thread}/model-observations", headers=AUTH).json()["turns"] == []
        )


def test_observation_store_failure_does_not_fail_http_answer(monkeypatch):
    settings = Settings(_env_file=None, WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True)
    app = create_app(runner=ObservedRunner(), settings=settings)

    def unavailable(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(app.state.observation_store, "save_call", unavailable)
    with TestClient(app) as client:
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
        ).json()["thread_id"]
        result = client.post(
            f"/threads/{thread}/runs/stream",
            json={"input": {"messages": [{"type": "human", "content": "hello"}]}},
            headers=AUTH,
        )
        assert result.status_code == 200
        data = client.get(f"/threads/{thread}/model-observations", headers=AUTH).json()
        assert data["turns"][0]["incomplete"] is True


async def test_closed_stream_records_cancelled_turn_and_releases_lease():
    from wattweave_energy_agent.server.app import RunStreamBody
    from wattweave_energy_agent.server.auth import Principal

    app = create_app(
        runner=ObservedRunner(),
        settings=Settings(_env_file=None, WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True),
    )
    app.state.thread_registry.register("dev-user", "plant_demo", "chat")
    endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", "") == "/threads/{thread_id}/runs/stream"
    )
    response = await endpoint(
        "chat",
        RunStreamBody(input={"messages": [{"type": "human", "content": "hello"}]}),
        Principal(user_id="dev-user"),
    )
    iterator = response.body_iterator
    await anext(iterator)
    await iterator.aclose()
    data = app.state.observation_store.read("chat", 10, 0)
    assert data[0]["status"] == "cancelled"
    assert not app.state.thread_registry.run_active("chat")
