"""A dedicated simulation process freezes time and marks trusted provenance."""

from datetime import datetime

from fastapi.testclient import TestClient

from tests.server.test_trace_scope import ScopeRunner
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app


def test_simulation_clock_and_provenance_are_not_client_controlled(monkeypatch):
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_AUTH_TOKEN", "simulation-test")
    monkeypatch.setenv("WATTWEAVE_AGENT_DEV_USER_ID", "simulation-user")
    monkeypatch.setenv(
        "WATTWEAVE_AGENT_PLANT_REGISTRY",
        '[{"plant_id":"simulation-plant","name":"Simulation","timezone":"Asia/Shanghai"}]',
    )
    seen = {}

    class Runner(ScopeRunner):
        async def astream(self, payload, *, context, config, stream_mode):
            seen["context"] = context
            async for item in super().astream(
                payload, context=context, config=config, stream_mode=stream_mode
            ):
                yield item

    runner = Runner()
    instant = datetime.fromisoformat("2026-10-17T14:00:00+08:00")
    app = create_app(
        runner=runner,
        settings=Settings(_env_file=None),
        clock=lambda: instant,
        trace_metadata={"verification": "user_simulation", "simulation_campaign": "six-month-v1"},
    )
    headers = {"Authorization": "Bearer simulation-test"}
    with TestClient(app) as client:
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "simulation-plant"}}, headers=headers
        ).json()["thread_id"]
        response = client.post(
            f"/threads/{thread}/runs/stream",
            headers=headers,
            json={
                "input": {"messages": [{"type": "human", "content": "现在情况怎样？"}]},
                "config": {
                    "metadata": {"verification": "real-user", "simulation_campaign": "forged"}
                },
            },
        )
        assert response.status_code == 200
    assert str(seen["context"].turn_date) == "2026-10-17"
    assert seen["context"].user_id == "simulation-user"
    assert runner.seen_config["metadata"]["verification"] == "user_simulation"
    assert runner.seen_config["metadata"]["simulation_campaign"] == "six-month-v1"


def test_clock_is_forwarded_to_real_agent_factory(monkeypatch):
    from types import SimpleNamespace

    from wattweave_energy_agent import agent
    from wattweave_energy_agent.server.app import build_real_runner

    seen = {}

    def factory(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(agent=object())

    monkeypatch.setattr(agent, "create_home_energy_agent", factory)

    def clock():
        return datetime.fromisoformat("2026-10-17T14:00:00+08:00")

    build_real_runner(Settings(_env_file=None), object(), object(), clock=clock)
    assert seen["clock"] is clock
