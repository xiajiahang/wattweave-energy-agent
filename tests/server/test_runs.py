"""run_events turns (mode, chunk) pairs into protocol SSE event tuples."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

from wattweave_energy_agent.server.runs import run_events, serialize_values


class EchoRunner:
    """Scripted runner: yields fixed (mode, chunk) pairs, remembers input."""

    def __init__(self, script: list[tuple[str, Any]]) -> None:
        self.script = script
        self.seen: dict[str, Any] = {}

    async def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self.seen["payload"] = payload
        self.seen.update(kwargs)
        for mode, chunk in self.script:
            yield mode, chunk

    async def aget_state(self, config: Any) -> Any:
        raise NotImplementedError


@pytest.mark.asyncio
async def test_run_events_sequence() -> None:
    runner = EchoRunner(
        [
            ("messages", (AIMessageChunk(content="你", id="ai-1"), {"checkpoint_ns": ""})),
            (
                "messages",
                (AIMessageChunk(content="好", id="ai-1"), {"checkpoint_ns": "task:c1:inner"}),
            ),
            (
                "values",
                {
                    "messages": [
                        HumanMessage(content="hi"),
                        AIMessageChunk(content="你好", id="ai-1"),
                    ],
                    "todos": [{"content": "t", "status": "pending"}],
                },
            ),
        ]
    )
    events = [
        (event, data)
        async for event, data in run_events(
            runner,
            {"messages": [HumanMessage(content="hi")]},
            context="CTX",
            run_config={"configurable": {"thread_id": "t1"}},
        )
    ]
    names = [event for event, _ in events]
    assert names[0] == "metadata"
    # SDK 1.0.0 legacy path: matchEventType only accepts "messages" (or
    # "messages|<ns>") — "messages/partial" is silently ignored.
    assert names[1:3] == ["messages", "messages"]
    assert names[3] == "values"
    assert names[-1] == "end"
    # payload is a [message_dict, metadata] tuple; message dicts are FLAT
    # ({type, content, id, ...}) — the SDK client can't read nested
    # ``{type, data}`` envelopes on the live-tuple path.
    partial = events[1][1]
    assert isinstance(partial, list)
    assert partial[0]["content"] == "你"
    assert partial[0]["id"] == "ai-1"
    assert partial[1] == {"checkpoint_ns": ""}
    assert events[2][1][1] == {"checkpoint_ns": "task:c1:inner"}
    # runner received the injected context + thread config
    assert runner.seen["context"] == "CTX"
    from uuid import UUID

    assert runner.seen["config"] == {
        "configurable": {"thread_id": "t1"},
        "run_id": UUID(events[0][1]["run_id"]),
    }


@pytest.mark.asyncio
async def test_run_events_error_event() -> None:
    class Boom(EchoRunner):
        async def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
            yield "messages", (AIMessageChunk(content="x", id="ai-1"), {})
            raise RuntimeError("mcp down")

    events = [
        (event, data)
        async for event, data in run_events(
            Boom(script=[]),
            {"messages": []},
            context=None,
            run_config={"configurable": {"thread_id": "t1"}},
        )
    ]
    names = [event for event, _ in events]
    assert "error" in names
    error_data = events[names.index("error")][1]
    assert error_data["message"] == "本次处理遇到问题，回答尚未完成，请稍后重试。"
    assert names[-2:] == ["error", "end"]


def test_serialize_values_serializes_messages_only() -> None:
    values = {
        "messages": [HumanMessage(content="hi")],
        "todos": [{"content": "t", "status": "pending"}],
    }
    out = serialize_values(values)
    assert isinstance(out["messages"][0], dict)
    # flat shape: {type, content, id, ...} — matches toMessageDict client-side
    assert out["messages"][0]["content"] == "hi"
    assert out["messages"][0]["type"] == "human"
    assert out["todos"] == values["todos"]


@pytest.mark.asyncio
async def test_internal_summary_never_enters_user_stream() -> None:
    runner = EchoRunner(
        [
            (
                "messages",
                (
                    AIMessageChunk(content="internal reasoning", id="summary"),
                    {
                        "lc_source": "summarization",
                        "langgraph_node": "SummarizationMiddleware.before_model",
                    },
                ),
            ),
            (
                "messages",
                (AIMessageChunk(content="normal answer", id="answer"), {"langgraph_node": "model"}),
            ),
            (
                "values",
                {
                    "messages": [
                        HumanMessage(
                            content="hidden summary",
                            additional_kwargs={"lc_source": "summarization"},
                        ),
                        HumanMessage(content="user question"),
                        AIMessageChunk(content="normal answer", id="answer"),
                    ],
                    "_summarization_event": {"summary": "private"},
                },
            ),
        ]
    )
    events = [item async for item in run_events(runner, {}, context=None, run_config={})]
    messages = [data for event, data in events if event == "messages"]
    assert len(messages) == 1
    assert messages[0][0]["content"] == "normal answer"
    values = next(data for event, data in events if event == "values")
    assert "_summarization_event" not in values
    assert [m["content"] for m in values["messages"]] == ["user question", "normal answer"]


@pytest.mark.asyncio
async def test_tool_tasks_forward_only_lifecycle_and_tool_names() -> None:
    runner = EchoRunner(
        [
            ("tasks", {"id": "m", "name": "model", "input": {"messages": "private"}}),
            (
                "tasks",
                {
                    "id": "t",
                    "name": "tools",
                    "input": [{"name": "get_plant_timeseries", "args": {"secret": "hidden"}}],
                },
            ),
            (
                "tasks",
                {
                    "id": "t",
                    "name": "tools",
                    "error": "private failure",
                    "result": {"messages": "private result"},
                },
            ),
        ]
    )
    events = [
        data
        async for event, data in run_events(runner, {}, context="CTX", run_config={})
        if event == "tasks"
    ]
    assert events == [
        {"id": "t", "name": "tools", "input": [{"name": "get_plant_timeseries"}]},
        {"id": "t", "name": "tools", "result": []},
    ]
    assert "tasks" in runner.seen["stream_mode"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script,expected",
    [
        ([], "暂时无法完成"),
        (
            [
                (
                    "messages",
                    (
                        AIMessageChunk(content=[{"type": "reasoning", "text": "private"}], id="a"),
                        {},
                    ),
                )
            ],
            "暂时无法完成",
        ),
    ],
)
async def test_failure_without_visible_answer(script: list, expected: str) -> None:
    class Boom(EchoRunner):
        async def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
            for item in self.script:
                yield item
            raise RuntimeError("private credential")

    events = [item async for item in run_events(Boom(script), {}, context=None, run_config={})]
    error = next(data for event, data in events if event == "error")
    assert expected in error["message"]
    assert "private" not in str(events)
    assert [event for event, _ in events][-2:] == ["error", "end"]


@pytest.mark.asyncio
async def test_real_graph_failed_tool_is_repaired_for_next_turn() -> None:
    from langchain.agents import create_agent
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.tools import tool
    from langgraph.checkpoint.memory import InMemorySaver

    from tests.conftest import FakeToolChatModel

    @tool
    def broken() -> str:
        """A read that cannot finish."""
        raise RuntimeError("private tool error")

    model = FakeToolChatModel(
        disable_streaming=True,
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"name": "broken", "args": {}, "id": "c1", "type": "tool_call"}],
                ),
                AIMessage(content="下一轮正常回答"),
            ]
        ),
    )
    graph = create_agent(model, tools=[broken], checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "repair"}}
    events = [
        item
        async for item in run_events(
            graph, {"messages": [HumanMessage(content="first")]}, context=None, run_config=config
        )
    ]
    assert any(event == "error" for event, _ in events)
    state = await graph.aget_state(config)
    results = [m for m in state.values["messages"] if isinstance(m, ToolMessage)]
    assert len(results) == 1 and results[0].tool_call_id == "c1"
    assert results[0].status == "error"
    assert "本次处理" not in str(state.values["messages"])
    second = [
        item
        async for item in run_events(
            graph, {"messages": [HumanMessage(content="second")]}, context=None, run_config=config
        )
    ]
    assert not any(event == "error" for event, _ in second)
    assert (await graph.aget_state(config)).values["messages"][-1].content == "下一轮正常回答"


@pytest.mark.asyncio
async def test_ready_card_before_failure_counts_as_answer() -> None:
    from tests.test_presentation import soc_data
    from wattweave_energy_agent.presentation.contracts import project

    event = {
        "type": "presentation",
        "event_version": 1,
        "answer_id": "a",
        "block_id": "b",
        "order": 0,
        "revision": 1,
        "component_version": 1,
        "status": "READY",
        "component": "energy_trend",
        "payload": project(
            "present_energy_trend", soc_data(), {"series": [{"metric": "batterySoc"}]}, "zh"
        ),
    }

    class Boom(EchoRunner):
        async def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
            yield "custom", event
            raise RuntimeError("private")

    events = [item async for item in run_events(Boom([]), {}, context=None, run_config={})]
    assert ("custom", event) in events
    assert next(data for kind, data in events if kind == "error")["message"] == (
        "本次处理遇到问题，回答尚未完成，请稍后重试。"
    )


@pytest.mark.asyncio
async def test_graph_failure_cancels_sibling_tool_task() -> None:
    import asyncio

    from langchain.agents import create_agent
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from langgraph.checkpoint.memory import InMemorySaver

    from tests.conftest import FakeToolChatModel

    started = asyncio.Event()
    stopped = asyncio.Event()

    @tool
    async def waiting() -> str:
        """Read that is still pending."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()
        return "unused"

    @tool
    async def broken() -> str:
        """Read that fails after its sibling starts."""
        await started.wait()
        raise RuntimeError("unrecoverable")

    model = FakeToolChatModel(
        disable_streaming=True,
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "waiting", "args": {}, "id": "c1", "type": "tool_call"},
                        {"name": "broken", "args": {}, "id": "c2", "type": "tool_call"},
                    ],
                ),
            ]
        ),
    )
    graph = create_agent(model, tools=[waiting, broken], checkpointer=InMemorySaver())
    events = [
        item
        async for item in run_events(
            graph,
            {"messages": [HumanMessage(content="reads")]},
            context=None,
            run_config={"configurable": {"thread_id": "parallel"}},
        )
    ]
    assert stopped.is_set()
    assert any(event == "error" for event, _ in events)
