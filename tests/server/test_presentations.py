"""Authenticated live and historical presentation events use the same snapshots."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.store.memory import InMemoryStore

from tests.server.test_runs import EchoRunner
from tests.test_plant_mcp_adapter import FakePlantMcpClient
from tests.test_presentation import StreamingToolModel, soc_data
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.lifecycle import build_manifest
from wattweave_energy_agent.presentation.storage import KINDS, namespace, stable_id
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.server.runs import run_events
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult

AUTH = {"Authorization": "Bearer test-token"}


def test_live_history_feedback_and_delete(monkeypatch):
    data = soc_data()
    ref = stable_id("result", "soc-query")
    model = StreamingToolModel(
        messages=iter(
            [
                AIMessage(
                    id="query",
                    content="过程文字",
                    tool_calls=[
                        dict(
                            name="get_plant_timeseries",
                            args=dict(
                                signals=["batterySoc"],
                                start=data["period"]["start"],
                                end=data["period"]["end"],
                            ),
                            id="soc-query",
                        )
                    ],
                ),
                AIMessage(
                    id="intro",
                    content="下降 40 个百分点。",
                    tool_calls=[
                        dict(
                            name="present_energy_trend",
                            args=dict(result_ref=ref, series=[dict(metric="batterySoc")]),
                            id="chart",
                        )
                    ],
                ),
                AIMessage(id="end", content=""),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    settings = Settings(
        _env_file=None,
        harness_mode="LIVE_MCP",
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106 -- test authentication
        WATTWEAVE_AGENT_DEV_USER_ID="u1",
    )
    store = InMemoryStore()
    handle = create_home_energy_agent(
        settings=settings,
        store=store,
        plant_mcp_client=FakePlantMcpClient(McpCallResult(data, False)),
    )
    app = create_app(runner=handle.agent, settings=settings)
    app.state.artifact_store = store
    app.state.checkpointer = handle.agent.checkpointer
    with TestClient(app) as client:
        thread = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
        ).json()["thread_id"]
        response = client.post(
            f"/threads/{thread}/runs/stream",
            json={
                "input": {"messages": [{"type": "human", "content": "昨晚 SOC 变化？"}]},
                "stream_mode": ["messages", "values", "custom"],
            },
            headers=AUTH,
        )
        custom = []
        for block in response.text.split("\n\n"):
            lines = block.splitlines()
            if lines and lines[0] == "event: custom":
                custom.append(json.loads(lines[1][6:]))
        ready = [e for e in custom if e.get("status") == "READY"]
        assert len(ready) == 1, response.text
        state = client.get(f"/threads/{thread}/state", headers=AUTH).json()
        manifest = state["values"]["answer_manifest"][0]
        assert manifest["status"] == "COMPLETE"
        assert [b["kind"] for b in manifest["blocks"]] == ["text", "component"]
        answer = manifest["answer_id"]
        trace = client.get(f"/threads/{thread}/messages/{answer}/trace", headers=AUTH)
        assert trace.status_code == 200
        alias_trace = client.get(f"/threads/{thread}/messages/intro/trace", headers=AUTH)
        assert alias_trace.json() == trace.json()
        url = f"/threads/{thread}/presentations?answer_id={answer}"
        assert client.get(url, headers=AUTH).json() == ready
        assert client.get(url).status_code == 401
        assert (
            client.get(
                "/threads/forged/presentations?answer_id=" + answer, headers=AUTH
            ).status_code
            == 404
        )
        other = client.post(
            "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=AUTH
        ).json()["thread_id"]
        assert (
            client.get(f"/threads/{other}/presentations?answer_id={answer}", headers=AUTH).json()
            == []
        )
        feedback = f"/threads/{thread}/messages/{answer}/feedback"
        assert client.put(feedback, json={"rating": "up"}, headers=AUTH).status_code == 200
        # The native text message resolves to the same answer-level record.
        assert (
            client.put(
                f"/threads/{thread}/messages/intro/feedback", json={"rating": "down"}, headers=AUTH
            ).status_code
            == 200
        )
        assert (
            client.get(f"/threads/{thread}/feedback", headers=AUTH).json()[0][
                "assistant_message_id"
            ]
            == answer
        )
        assert client.delete(feedback, headers=AUTH).status_code == 200
        assert client.get(f"/threads/{thread}/feedback", headers=AUTH).json() == []
        ctx = AgentRuntimeContext("u1", "plant_demo", "Asia/Shanghai", conversation_id=thread)
        assert all(store.search(namespace(ctx, k)) for k in KINDS)
        assert client.delete(f"/threads/{thread}", headers=AUTH).status_code == 200
        assert all(not store.search(namespace(ctx, k)) for k in KINDS)


async def test_invalid_custom_is_dropped():
    events = [
        e
        async for e in run_events(
            EchoRunner([("custom", {"type": "presentation", "user_id": "secret"})]),
            {"messages": []},
            context=None,
            run_config={},
        )
    ]
    assert all(name != "custom" for name, _ in events)


@pytest.mark.parametrize("termination", ["STOPPED", "FAILED"])
async def test_stream_termination_finalizes_durable_answer(termination):
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="c")
    store = InMemoryStore()
    manifest = build_manifest(
        [
            HumanMessage(id="h", content="hi"),
            AIMessage(
                id="a",
                content="",
                tool_calls=[dict(name="present_energy_trend", args={}, id="call")],
            ),
        ]
    )
    store.put(namespace(ctx, KINDS[2]), manifest["answer_id"], manifest)

    class Interrupted(EchoRunner):
        async def astream(self, *args, **kwargs):
            yield "custom", {"type": "answer_manifest", "event_version": 1, "answer": manifest}
            if termination == "STOPPED":
                raise asyncio.CancelledError()
            raise RuntimeError("failed")

    try:
        _ = [
            e
            async for e in run_events(
                Interrupted([]),
                {"messages": []},
                context=ctx,
                run_config={},
                presentation_store=store,
            )
        ]
    except asyncio.CancelledError:
        assert termination == "STOPPED"
    answer = store.get(namespace(ctx, KINDS[2]), manifest["answer_id"])
    assert answer.value["status"] == termination
    block = manifest["blocks"][0]
    assert (
        store.get(namespace(ctx, KINDS[1]), block["block_id"]).value["event"]["status"]
        == "CANCELED"
    )
