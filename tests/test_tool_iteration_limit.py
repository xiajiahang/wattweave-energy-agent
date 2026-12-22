"""Deterministic graph tests for the exploration boundary and turn reset."""

import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import ToolException, tool
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from tests.conftest import FakeToolChatModel, make_ctx
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.middleware.tool_iteration_limit import ToolIterationLimit


class RecordingModel(FakeToolChatModel):
    choices: list[Any] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        self.choices.append(kwargs.get("tool_choice"))
        return super().bind_tools(tools, **kwargs)


@tool
def lookup(fail: bool = False) -> str:
    """Read a test value."""
    if fail:
        raise ToolException("temporary failure")
    return "evidence"


lookup.handle_tool_error = True


def scripted(rounds: int, turns: int = 1) -> RecordingModel:
    messages = []
    for turn in range(turns):
        for index in range(rounds):
            messages.append(AIMessage(content="", tool_calls=[
                {"name": "lookup", "args": {"fail": index == 0}, "id": f"{turn}-{index}-a"},
                {"name": "lookup", "args": {}, "id": f"{turn}-{index}-b"},
            ]))
        messages.append(AIMessage(content="answer from available evidence"))
    return RecordingModel(messages=iter(messages))


def test_default_boundary_multiple_tools_errors_and_checkpoint_reset() -> None:
    model = scripted(8, turns=2)
    agent = create_agent(model, tools=[lookup], middleware=[ToolIterationLimit()],
                         checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "same-chat"}, "recursion_limit": 100}
    for _ in range(2):
        result = agent.invoke({"messages": [{"role": "user", "content": "questions"}]}, config)
        assert result["completed_model_iterations"] == 9
        assert result["messages"][-1].content == "answer from available evidence"
    assert model.choices == ([None] * 8 + ["none"]) * 2
    assert sum(isinstance(m, ToolMessage) for m in result["messages"]) == 32
    assert any(isinstance(m, ToolMessage) and m.status == "error" for m in result["messages"])


@pytest.mark.asyncio
async def test_async_boundary_and_reset() -> None:
    model = scripted(1, turns=2)
    agent = create_agent(model, tools=[lookup], middleware=[ToolIterationLimit(1)],
                         checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "async-chat"}}
    for _ in range(2):
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": "question"}]}, config,
        )
        assert result["completed_model_iterations"] == 2
    assert model.choices == [None, "none", None, "none"]


def test_factory_registers_limit_and_normal_answer_ends_early(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = RecordingModel(messages=iter([AIMessage(content="answer")]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    handle = create_home_energy_agent(
        settings=Settings(harness_mode="ANSWER_ONLY", max_tool_iterations=1),
    )
    handle.invoke({"messages": [{"role": "user", "content": "question"}]}, make_ctx())
    assert model.choices == [None]
    assert "ToolIterationLimit.before_agent" in handle.agent.get_graph().nodes


@pytest.mark.parametrize("value", [0, -1])
def test_settings_reject_nonpositive_limit(value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(max_tool_iterations=value)


@pytest.mark.asyncio
async def test_concurrent_invocations_share_middleware_without_sharing_counts() -> None:
    middleware = ToolIterationLimit(1)
    models = [scripted(1), scripted(1)]
    agents = [create_agent(model, tools=[lookup], middleware=[middleware]) for model in models]
    results = await asyncio.gather(*(
        agent.ainvoke({"messages": [{"role": "user", "content": "question"}]})
        for agent in agents
    ))
    assert [result["completed_model_iterations"] for result in results] == [2, 2]
    assert [model.choices for model in models] == [[None, "none"], [None, "none"]]
