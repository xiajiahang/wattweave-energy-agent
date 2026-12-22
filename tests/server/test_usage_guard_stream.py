"""Usage Guard is enforced on the actual SSE run endpoint."""

from decimal import Decimal
from typing import Any

from fakeredis import FakeRedis
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.fake_runner import FakeAgentRunner
from wattweave_energy_agent.usage_guard import UsageGuard, UsageLimits

_AUTH = {"Authorization": "Bearer test-token"}


def _client(*, monthly_requests: int = 300) -> TestClient:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 - test credential
        WATTWEAVE_AGENT_DEV_USER_ID="u1",
    )
    app = create_app(
        runner=FakeAgentRunner(), settings=settings,
        usage_guard=UsageGuard(FakeRedis(), UsageLimits(monthly_requests=monthly_requests)),
    )
    return TestClient(app)


def _thread(client: TestClient) -> str:
    return client.post(
        "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=_AUTH,
    ).json()["thread_id"]


def _body(request_id: str) -> dict[str, object]:
    return {
        "input": {"messages": [{"type": "human", "content": "今天用了多少电？"}]},
        "config": {"configurable": {"request_id": request_id}},
        "stream_mode": ["messages", "values"],
    }


def test_stream_is_counted_once_and_retry_replays_answer() -> None:
    client = _client(monthly_requests=1)
    thread_id = _thread(client)
    url = f"/threads/{thread_id}/runs/stream"
    first = client.post(url, json=_body("r1"), headers=_AUTH)
    assert first.status_code == 200
    assert "今日用电 12.3 度" in first.text
    usage = client.get(f"/threads/{thread_id}/usage", headers=_AUTH)
    assert usage.status_code == 200
    assert usage.json()["used"] == 1
    assert usage.json()["timezone"] == "Asia/Shanghai"

    retry = client.post(url, json=_body("r1"), headers=_AUTH)
    assert retry.status_code == 200
    assert retry.text == first.text

    denied = client.post(url, json=_body("r2"), headers=_AUTH)
    assert denied.status_code == 429
    assert denied.json()["detail"]["code"] == "MONTHLY_LIMITED"
    assert denied.json()["detail"]["retryAt"]


def test_stream_requires_request_id_when_guard_is_enabled() -> None:
    client = _client()
    thread_id = _thread(client)
    response = client.post(
        f"/threads/{thread_id}/runs/stream",
        json={"input": {"messages": [{"type": "human", "content": "hi"}]}},
        headers=_AUTH,
    )
    assert response.status_code == 422


def test_usage_endpoint_requires_thread_ownership() -> None:
    client = _client()
    response = client.get("/threads/plant:plant_demo:user:other:s:x/usage", headers=_AUTH)
    assert response.status_code == 404


class CostlyRunner(FakeAgentRunner):
    async def astream(  # type: ignore[override]
        self, payload: Any, *, context: Any, config: Any, stream_mode: Any
    ) -> Any:
        message = AIMessage(
            content="ok",
            usage_metadata={
                "input_tokens": 1000, "output_tokens": 100,
                "total_tokens": 1100, "input_token_details": {"cache_read": 500},
            },
        )
        config["callbacks"][0].on_llm_end(
            LLMResult(generations=[[ChatGeneration(message=message)]])
        )
        async for event in super().astream(
            payload, context=context, config=config, stream_mode=stream_mode
        ):
            yield event


def test_model_cost_is_settled_after_stream() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 - test credential
    )
    client = TestClient(create_app(
        runner=CostlyRunner(), settings=settings,
        usage_guard=UsageGuard(FakeRedis(), UsageLimits(monthly_usd=Decimal("0.002"))),
    ))
    thread_id = _thread(client)
    url = f"/threads/{thread_id}/runs/stream"
    assert client.post(url, json=_body("r1"), headers=_AUTH).status_code == 200
    denied = client.post(url, json=_body("r2"), headers=_AUTH)
    assert denied.status_code == 429
    assert denied.json()["detail"]["code"] == "COST_LIMITED"


def test_startup_recovery_failure_blocks_server(monkeypatch) -> None:
    import pytest

    guard = UsageGuard(FakeRedis())

    def fail() -> int:
        raise RuntimeError("recovery failed")

    monkeypatch.setattr(guard, "recover_interrupted", fail)
    app = create_app(runner=FakeAgentRunner(), usage_guard=guard)
    with pytest.raises(RuntimeError, match="recovery failed"), TestClient(app):
        pytest.fail("server must not accept requests")


def test_startup_recovers_before_serving() -> None:
    from wattweave_energy_agent.context import AgentRuntimeContext

    guard = UsageGuard(FakeRedis())
    context = AgentRuntimeContext(user_id="u1", plant_id="plant_demo", timezone="Asia/Shanghai")
    original = guard.admit(context, "restart")
    assert original.ticket is not None
    app = create_app(runner=FakeAgentRunner(), usage_guard=guard)
    with TestClient(app):
        assert guard.admit(context, "restart").ticket is not None


async def test_cancel_before_stream_settles_admission_and_releases_lease(monkeypatch):
    import asyncio

    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.server.app import RunStreamBody
    from wattweave_energy_agent.server.auth import Principal
    from wattweave_energy_agent.server.threads import derive_thread_id

    guard = UsageGuard(FakeRedis())
    app = create_app(runner=FakeAgentRunner(), settings=Settings(_env_file=None), usage_guard=guard)
    tid = derive_thread_id('u1', 'plant_demo')
    app.state.thread_registry.register('u1', 'plant_demo', tid)
    entered = asyncio.Event()
    async def stalled(*args):
        entered.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(app.state.title_tasks, 'start', stalled)
    endpoint = next(route.endpoint for route in app.routes
                    if getattr(route, 'path', '') == '/threads/{thread_id}/runs/stream')
    task = asyncio.create_task(endpoint(tid, RunStreamBody(**_body('cancelled')), Principal('u1')))
    await entered.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not app.state.thread_registry.run_active(tid)
    ctx = AgentRuntimeContext(user_id='u1', plant_id='plant_demo', timezone='Asia/Shanghai')
    result = guard.admit(ctx, 'cancelled')
    assert result.ticket is None
    assert result.result.code == 'NO_ANSWER'
    assert guard.status(ctx)['used'] == 0
