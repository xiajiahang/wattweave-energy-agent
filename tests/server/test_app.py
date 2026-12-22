"""Protocol endpoints end-to-end against the FastAPI app + FakeAgentRunner.

Settings carry ``validation_alias`` (constructor kwargs use env names), so
tests set them via monkeypatch. Message wire envelopes are ``{type, data}``
(message_to_dict), so content lives under ``data.content``.
"""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

AUTH = {"Authorization": "Bearer test-token"}
_REGISTRY = (
    '[{"plant_id": "plant_demo", "name": "示例", "timezone": "Asia/Shanghai"}]'
)


def _settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_AUTH_TOKEN", "test-token")
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_USER_ID", "u1")
    monkeypatch.setenv("WATTWEAVE_AGENT_PLANT_REGISTRY", _REGISTRY)
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    return TestClient(create_app(runner=FakeAgentRunner(), settings=_settings(monkeypatch)))


def _create_thread(client: TestClient) -> str:
    response = client.post(
        "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
    )
    assert response.status_code == 200, response.text
    return response.json()["thread_id"]


def _parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        lines = block.splitlines()
        event = next(line for line in lines if line.startswith("event: "))
        data = next(line for line in lines if line.startswith("data: "))
        events.append(
            (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        )
    return events


def test_info(client: TestClient) -> None:
    assert client.get("/info").json()["version"]


def test_plants_requires_auth(client: TestClient) -> None:
    assert client.get("/plants").status_code == 401


def test_create_thread_returns_derived_id(client: TestClient) -> None:
    thread_id = _create_thread(client)
    assert thread_id.startswith("plant:plant_demo:user:u1:s:")


def test_create_thread_requires_plant(client: TestClient) -> None:
    response = client.post("/threads", json={"metadata": {}}, headers=AUTH)
    assert response.status_code == 422


def test_list_threads_scoped_to_user(client: TestClient) -> None:
    _create_thread(client)
    response = client.get("/threads", headers=AUTH)
    items = response.json()
    assert items and items[0]["threadId"].startswith("plant:plant_demo:user:u1:s:")


def test_run_stream_event_sequence(client: TestClient) -> None:
    thread_id = _create_thread(client)
    with client.stream(
        "POST",
        f"/threads/{thread_id}/runs/stream",
        json={"input": {"messages": [{"type": "human", "content": "hi"}]}},
        headers=AUTH,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(chunk for chunk in response.iter_text())

    events = _parse_sse(body)
    names = [name for name, _ in events]
    assert names[0] == "metadata"
    assert "messages" in names
    assert "values" in names
    assert names[-1] == "end"
    values_event = next(data for name, data in events if name == "values")
    assert values_event["todos"][0]["content"] == "读取今日用电"


def test_state_replays_after_run(client: TestClient) -> None:
    thread_id = _create_thread(client)
    with client.stream(
        "POST",
        f"/threads/{thread_id}/runs/stream",
        json={"input": {"messages": [{"type": "human", "content": "hi"}]}},
        headers=AUTH,
    ) as response:
        body = "".join(chunk for chunk in response.iter_text())
    assert "end" in body

    state = client.get(f"/threads/{thread_id}/state", headers=AUTH).json()
    assert state["values"]["messages"][0]["content"] == "hi"
    assert state["checkpoint"]["thread_id"] == thread_id


def test_cross_user_thread_is_404(client: TestClient) -> None:
    response = client.get(
        "/threads/plant:plant_demo:user:someone_else:s:x/state", headers=AUTH
    )
    assert response.status_code == 404


def test_unknown_plant_is_404(client: TestClient) -> None:
    response = client.post(
        "/threads", json={"metadata": {"plantId": "nope"}}, headers=AUTH
    )
    assert response.status_code == 404


def test_history_returns_empty_page(client: TestClient) -> None:
    # useStream hydrates via POST history; 404 makes the SDK retry forever
    thread_id = _create_thread(client)
    response = client.post(
        f"/threads/{thread_id}/history",
        json={"limit": 20},
        headers=AUTH,
    )
    assert response.status_code == 200
    assert response.json() == []


def test_run_stream_rejects_empty_messages(client: TestClient) -> None:
    thread_id = _create_thread(client)
    response = client.post(
        f"/threads/{thread_id}/runs/stream",
        json={"input": {"messages": []}},
        headers=AUTH,
    )
    assert response.status_code == 422


class CapturingRunner(FakeAgentRunner):
    """Records the injected runtime context for the trust-boundary test."""

    def __init__(self) -> None:
        super().__init__()
        self.seen_context: object = None

    async def astream(  # type: ignore[override]
        self, payload: Any, *, context: Any, config: Any, stream_mode: Any
    ) -> Any:
        self.seen_context = context
        async for pair in super().astream(
            payload, context=context, config=config, stream_mode=stream_mode
        ):
            yield pair


def test_runtime_context_injected_server_side(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CapturingRunner()
    client = TestClient(create_app(runner=runner, settings=_settings(monkeypatch)))
    created = client.post(
        "/threads",
        json={"metadata": {"plantId": "plant_demo"}},
        headers=AUTH,
    ).json()
    with client.stream(
        "POST",
        f"/threads/{created['thread_id']}/runs/stream",
        json={"input": {"messages": [{"type": "human", "content": "hi"}]}},
        headers=AUTH,
    ) as response:
        "".join(chunk for chunk in response.iter_text())

    assert runner.seen_context is not None
    assert runner.seen_context.user_id == "u1"
    assert runner.seen_context.plant_id == "plant_demo"
    assert runner.seen_context.timezone == "Asia/Shanghai"
    assert runner.seen_context.turn_date is not None
