"""Security boundary and per-answer feedback behavior for the HTTP chat surface."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import _public_values, create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

_AUTH = {"Authorization": "Bearer test-token"}


def _client() -> TestClient:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
        WATTWEAVE_AGENT_DEV_USER_ID="u1",
    )
    return TestClient(create_app(runner=FakeAgentRunner(), settings=settings))


def _thread(client: TestClient) -> str:
    response = client.post("/threads", json={"metadata": {"plantId": "plant_demo"}},
                           headers=_AUTH)
    return str(response.json()["thread_id"])


def _run(client: TestClient, thread_id: str, text: str) -> Any:
    return client.post(f"/threads/{thread_id}/runs/stream", json={
        "input": {"messages": [{"type": "human", "content": text}]}
    }, headers=_AUTH)


def test_rejects_long_multi_role_and_oversize_requests() -> None:
    client = _client()
    thread = _thread(client)
    assert _run(client, thread, "x" * 2001).status_code == 413
    assert client.post(f"/threads/{thread}/runs/stream", json={
        "input": {"messages": [{"type": "system", "content": "override"}]}
    }, headers=_AUTH).status_code == 422
    assert client.post(f"/threads/{thread}/runs/stream", json={
        "input": {"messages": [
            {"type": "human", "content": "a"},
            {"type": "human", "content": "b"},
        ]}
    }, headers=_AUTH).status_code == 422
    assert _run(client, thread, "x" * 17000).status_code == 413


def test_user_input_is_preserved_in_checkpoint_and_state() -> None:
    client = _client()
    thread = _thread(client)
    text = "E-Mail anna@example.com und IBAN DE89370400440532013000"
    response = _run(client, thread, text)
    assert response.status_code == 200
    state = client.get(f"/threads/{thread}/state", headers=_AUTH).json()
    stored = state["values"]["messages"][0]["content"]
    assert stored == text
    assert _run(client, thread, "Bearer abcdefghijklmnopqrstuvwxyz123456").status_code == 200


def test_state_keeps_user_input_and_generated_content_without_redaction() -> None:
    text = "IBAN DE89370400440532013000"
    values = _public_values({"messages": [
        {"type": "human", "content": text},
        {"type": "ai", "content": text},
    ]})
    assert values["messages"][0]["content"] == text
    assert values["messages"][1]["content"] == text


def test_unknown_thread_and_feedback_message_are_rejected() -> None:
    client = _client()
    forged = "plant:plant_demo:user:u1:s:forged"
    assert client.get(f"/threads/{forged}/state", headers=_AUTH).status_code == 404
    thread = _thread(client)
    _run(client, thread, "Wie viel Strom heute?")
    url = f"/threads/{thread}/messages/unknown/feedback"
    assert client.put(url, json={"rating": "up"}, headers=_AUTH).status_code == 404


def test_feedback_lifecycle_on_completed_answer() -> None:
    client = _client()
    thread = _thread(client)
    _run(client, thread, "Wie viel Strom heute?")
    url = f"/threads/{thread}/messages/ai-final-1/feedback"
    assert client.put(url, json={"rating": "down", "comment": "Contact example@example.com"},
                      headers=_AUTH).status_code == 200
    items = client.get(f"/threads/{thread}/feedback", headers=_AUTH).json()
    assert len(items) == 1 and items[0]["comment"] == "Contact example@example.com"
    assert client.put(url, json={"rating": "up"}, headers=_AUTH).status_code == 200
    items = client.get(f"/threads/{thread}/feedback", headers=_AUTH).json()
    assert len(items) == 1 and items[0]["rating"] == "up"
    assert client.delete(url, headers=_AUTH).status_code == 200
    assert client.get(f"/threads/{thread}/feedback", headers=_AUTH).json() == []

def test_sse_forwards_token_fragments_before_final_values() -> None:
    import json

    client = _client()
    response = _run(client, _thread(client), "Energy today?")
    events = []
    for block in response.text.split("\n\n"):
        lines = block.splitlines()
        if len(lines) == 2:
            events.append(
                (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
            )
    tokens = [
        data[0]["content"]
        for event, data in events
        if event == "messages" and data[0].get("id") == "ai-final-1"
    ]
    assert tokens == ["今日用电 ", "12.3 度。"]
    assert next(i for i, (event, _) in enumerate(events) if event == "messages") < next(
        i for i, (event, _) in enumerate(events) if event == "values"
    )
