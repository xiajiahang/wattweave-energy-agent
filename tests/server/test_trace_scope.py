"""HTTP monitoring scope comes from deployment settings, never request metadata."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner


class ScopeRunner(FakeAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self.seen_config: dict[str, Any] = {}

    async def astream(  # type: ignore[override]
        self, payload: Any, *, context: Any, config: Any, stream_mode: Any
    ) -> Any:
        self.seen_config = config
        async for pair in super().astream(
            payload, context=context, config=config, stream_mode=stream_mode
        ):
            yield pair


@pytest.mark.parametrize("source", [None, "business", "evaluation"])
def test_scope_is_deployment_owned(monkeypatch: pytest.MonkeyPatch, source: str | None) -> None:
    monkeypatch.delenv("WATTWEAVE_TRACE_TRAFFIC_SOURCE", raising=False)
    if source:
        monkeypatch.setenv("WATTWEAVE_TRACE_TRAFFIC_SOURCE", source)
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_AUTH_TOKEN", "test-token")
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_USER_ID", "u1")
    monkeypatch.setenv(
        "WATTWEAVE_AGENT_PLANT_REGISTRY",
        '[{"plant_id":"plant_demo","name":"Demo","timezone":"Asia/Shanghai"}]',
    )
    runner = ScopeRunner()
    app = create_app(runner=runner, settings=Settings(_env_file=None))  # type: ignore[call-arg]
    headers = {"Authorization": "Bearer test-token"}
    with TestClient(app) as client:
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=headers
        ).json()["thread_id"]
        response = client.post(
            f"/threads/{thread}/runs/stream",
            json={
                "input": {"messages": [{"type": "human", "content": "hello"}]},
                "config": {"metadata": {"wattweave_traffic_source": "forged"}},
            },
            headers=headers,
        )
        assert response.status_code == 200
    assert runner.seen_config["metadata"] == {
        "wattweave_traffic_source": source or "internal",
        "wattweave_entrypoint": "http_chat",
        "wattweave_trace_role": "conversation_turn",
    }


def test_unknown_traffic_source_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WATTWEAVE_TRACE_TRAFFIC_SOURCE", "typo")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]
