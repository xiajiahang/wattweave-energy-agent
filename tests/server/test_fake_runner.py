"""FakeAgentRunner: deterministic script — tokens, tool call, todos, final."""

from typing import Any

import pytest

from wattweave_energy_agent.server.fake_runner import FakeAgentRunner


@pytest.mark.asyncio
async def test_stream_script_order_and_state() -> None:
    runner = FakeAgentRunner()
    config = {"configurable": {"thread_id": "t1"}}
    payload = {"messages": [{"type": "human", "content": "今天用电情况怎么样？"}]}

    modes = []
    chunks: list[Any] = []
    async for mode, chunk in runner.astream(
        payload, context=None, config=config, stream_mode=["messages", "values"]
    ):
        modes.append(mode)
        # messages mode yields (chunk, metadata) tuples, like the real graph
        chunks.append(chunk[0] if isinstance(chunk, tuple) else chunk)

    assert modes[0] == "messages"
    assert modes.count("values") >= 2  # at least: todos set, final state
    # tool call emitted exactly once with the scripted name
    tool_chunks = [c for c in chunks if getattr(c, "tool_call_chunks", None)]
    assert len(tool_chunks) == 1
    assert tool_chunks[0].tool_call_chunks[0]["name"] == "get_daily_stats"

    state = await runner.aget_state(config)
    assert state.values["todos"][0]["status"] == "completed"
    assert any(
        getattr(m, "tool_call_id", None) == "call-1" for m in state.values["messages"]
    )


@pytest.mark.asyncio
async def test_threads_are_isolated() -> None:
    runner = FakeAgentRunner()
    await runner.aget_state({"configurable": {"thread_id": "fresh"}})
    runner2 = FakeAgentRunner()
    config = {"configurable": {"thread_id": "t9"}}
    async for _ in runner2.astream(
        {"messages": [{"type": "human", "content": "hi"}]},
        context=None,
        config=config,
        stream_mode=["messages"],
    ):
        break
    state = await runner2.aget_state(config)
    assert len(state.values["messages"]) >= 1
