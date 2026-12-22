"""Agent factory + three harness modes, end to end with a scripted model."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.conftest import FakeToolChatModel, make_ctx
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import thread_id_for
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES


def _settings(mode: str) -> Settings:
    return Settings(
        harness_mode=mode,  # type: ignore[arg-type]
        openai_api_key="sk-test",
    )


def _tool_call_msg(name: str, args: dict[str, Any], call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


# ---------------------------------------------------------------------------
# thread_id derivation
# ---------------------------------------------------------------------------


def test_thread_id_encodes_plant_and_user() -> None:
    ctx_a = make_ctx(plant_id="plant_a")
    ctx_b = make_ctx(plant_id="plant_b")
    assert thread_id_for(ctx_a) != thread_id_for(ctx_b)
    assert thread_id_for(ctx_a) == "plant:plant_a:user:u_test"
    assert thread_id_for(ctx_b).startswith("plant:plant_b:user:")


def test_factory_thread_prefix_isolates_same_identity_in_shared_checkpointer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lost prefix must mix histories even when the saver is shared."""
    from langgraph.checkpoint.memory import MemorySaver

    saver = MemorySaver()
    models = iter([
        FakeToolChatModel(messages=iter([AIMessage(content="A1"), AIMessage(content="A2")])),
        FakeToolChatModel(messages=iter([AIMessage(content="B1")])),
    ])
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: next(models))
    a = create_home_energy_agent(
        settings=_settings("ANSWER_ONLY"), checkpointer=saver, thread_id_prefix="eval:a",
    )
    b = create_home_energy_agent(
        settings=_settings("ANSWER_ONLY"), checkpointer=saver, thread_id_prefix="eval:b",
    )
    ctx = make_ctx(plant_id="plant_a")
    for handle, message in [(a, "first A"), (b, "first B"), (a, "second A")]:
        handle.invoke(
            {"messages": [{"role": "user", "content": message}]}, ctx,
            {"configurable": {"thread_id": "untrusted-override"}},
        )
    state_a = a.agent.get_state({"configurable": {"thread_id": "eval:a:plant:plant_a:user:u_test"}})
    state_b = b.agent.get_state({"configurable": {"thread_id": "eval:b:plant:plant_a:user:u_test"}})
    assert [m.content for m in state_a.values["messages"] if m.type == "human"] == [
        "first A", "second A",
    ]
    assert [m.content for m in state_b.values["messages"] if m.type == "human"] == ["first B"]
    assert saver.get_tuple({"configurable": {"thread_id": "untrusted-override"}}) is None


# ---------------------------------------------------------------------------
# Factory wiring per mode
# ---------------------------------------------------------------------------


def test_agent_reads_shared_knowledge_through_registered_filesystem_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeToolChatModel(messages=iter([
        _tool_call_msg("read_file", {
            "file_path": "/shared/home-energy/references/knowledge/home-energy-system.md",
        }),
        AIMessage(content="读取完成。"),
    ]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    handle = create_home_energy_agent(settings=_settings("ANSWER_ONLY"))
    ctx = make_ctx()
    handle.invoke({"messages": [{"role": "user", "content": "解释系统组成"}]}, ctx)
    state = handle.agent.get_state({"configurable": {"thread_id": thread_id_for(ctx)}})
    results = [m for m in state.values["messages"] if isinstance(m, ToolMessage)]
    assert len(results) == 1
    assert results[0].status == "success"
    assert "PV" in str(results[0].content)
    assert "Load" in str(results[0].content)


def test_answer_only_binds_no_plant_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeToolChatModel(messages=iter([AIMessage(content="好的")]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    handle = create_home_energy_agent(settings=_settings("ANSWER_ONLY"))

    assert handle.mode == "ANSWER_ONLY"
    plant_bound = [t for t in model.bound_tools if t in PLANT_TOOL_NAMES]
    assert plant_bound == []


def test_current_time_tool_uses_trusted_context_and_marks_rollover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeToolChatModel(messages=iter([
        _tool_call_msg("get_current_time", {}),
        AIMessage(content="现在是 00:01。"),
    ]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    instants = iter([
        datetime(2026, 9, 29, 15, 59, tzinfo=UTC),
        datetime(2026, 9, 29, 16, 1, tzinfo=UTC),
    ])
    handle = create_home_energy_agent(
        settings=_settings("ANSWER_ONLY"), clock=lambda: next(instants)
    )
    ctx = make_ctx()
    handle.invoke({"messages": [{"role": "user", "content": "现在几点？"}]}, ctx)
    state = handle.agent.get_state({"configurable": {"thread_id": thread_id_for(ctx)}})
    result = next(m for m in state.values["messages"] if isinstance(m, ToolMessage))
    assert result.status == "success"
    assert '"crossedTurnDate": true' in str(result.content)
    assert '"turnDate": "2026-09-29"' in str(result.content)
    assert "plant_demo" not in str(result.content)


@pytest.mark.parametrize("mode", ["ANSWER_ONLY", "ROUTING_ONLY", "INTERCEPT_FIRST_TOOL_CALL"])
def test_agent_excludes_todo_and_subagent_tools(
    monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    model = FakeToolChatModel(messages=iter([AIMessage(content="好的")]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    handle = create_home_energy_agent(settings=_settings(mode))
    handle.invoke({"messages": [{"role": "user", "content": "分析一下"}]}, make_ctx())

    assert "write_todos" not in model.bound_tools
    assert "task" not in model.bound_tools


def test_intercept_mode_binds_seven_plant_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeToolChatModel(messages=iter([AIMessage(content="done")]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("INTERCEPT_FIRST_TOOL_CALL"))

    assert handle.mode == "INTERCEPT_FIRST_TOOL_CALL"
    assert handle.first_tool_intercept is not None

    # Tools bind lazily at invoke time.
    resp = handle.invoke({"messages": [{"role": "user", "content": "hi"}]}, ctx)
    assert resp.message == "done"
    for name in (
        "get_plant_snapshot",
        "get_plant_context",
        "get_plant_configuration",
        "get_plant_timeseries",
        "get_plant_events",
        "get_plant_statistics",
        "diagnose_plant_behavior",
    ):
        assert name in model.bound_tools


class _LiveClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        self.calls.append((name, arguments))
        return self._result()

    async def acall_tool(
        self, name: str, arguments: dict[str, object]
    ) -> McpCallResult:
        self.calls.append((name, arguments))
        return self._result()

    @staticmethod
    def _result() -> McpCallResult:
        return McpCallResult({
            "plantId": "plant_demo", "name": "Home",
            "timezone": "Asia/Shanghai", "currency": "CNY",
            "ratings": {}, "capabilities": {},
            "contractVersions": {"toolSchema": "4.0.0"},
        }, is_error=False)


def test_live_mcp_mode_executes_adapter_tool_without_intercept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = iter([
        _tool_call_msg("get_plant_context", {}),
        AIMessage(content="已读取家庭电站信息。"),
    ])
    model = FakeToolChatModel(messages=script)
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    ctx = make_ctx(plant_id="plant_demo")
    client = _LiveClient()
    handle = create_home_energy_agent(
        settings=_settings("LIVE_MCP"), plant_mcp_client=client,
    )

    response = handle.invoke(
        {"messages": [{"role": "user", "content": "我的系统配置是什么？"}]},
        ctx,
    )

    assert handle.mode == "LIVE_MCP"
    assert handle.first_tool_intercept is None
    assert client.calls == [("get_plant_context", {"plantId": "plant_demo"})]
    assert response.message == "已读取家庭电站信息。"
    assert "write_todos" in model.bound_tools
    assert "task" in model.bound_tools
    assert all(
        "plantId" not in schema and "plant_id" not in schema
        for schema in model.bound_tool_schemas.values()
    )


def test_runtime_identity_never_reaches_model_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decision 1: user_id/plant_id stay out of every model-visible message."""
    script = iter([
        _tool_call_msg("get_plant_context", {}),
        AIMessage(content="已读取家庭电站信息。"),
    ])

    class RecordingModel(FakeToolChatModel):
        received_prompts: list[list] = []

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
            self.received_prompts.append(list(messages))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = RecordingModel(messages=script)
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    ctx = make_ctx(plant_id="plant_demo")
    handle = create_home_energy_agent(
        settings=_settings("LIVE_MCP"),
        plant_mcp_client=_LiveClient(),
    )

    handle.invoke(
        {"messages": [{"role": "user", "content": "我的系统配置是什么？"}]},
        ctx,
    )

    assert model.received_prompts
    state = handle.agent.get_state({"configurable": {"thread_id": thread_id_for(ctx)}})
    assert {skill["name"] for skill in state.values["skills_metadata"]} == {"home-energy-advice"}
    for messages in model.received_prompts:
        system_messages = [m for m in messages if getattr(m, "type", None) == "system"]
        assert len(system_messages) == 1
        system_text = str(system_messages[0].content)
        assert "## Domain Operating Guide" not in system_text
        assert system_text.count("## Knowledge Index") == 1
        for message in messages:
            if getattr(message, "type", None) in ("system", "human"):
                text = str(getattr(message, "content", ""))
                assert "u_test" not in text
                assert "plant_demo" not in text

    system_texts = [
        str(m.content)
        for messages in model.received_prompts
        for m in messages
        if getattr(m, "type", None) == "system"
    ]
    assert any("## Current Plant Date" in text for text in system_texts)
    assert all("# WattWeave Energy Agent System Prompt" not in text for text in system_texts)
    assert all("Version:" not in text for text in system_texts)


# ---------------------------------------------------------------------------
# E2E: INTERCEPT mode short-circuits the first Plant tool call
# ---------------------------------------------------------------------------


def test_intercept_first_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    script = iter(
        [
            _tool_call_msg("get_plant_snapshot", {}),
            AIMessage(content="done"),
        ]
    )
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("INTERCEPT_FIRST_TOOL_CALL"))

    resp = handle.invoke(
        {"messages": [{"role": "user", "content": "现在发电情况怎么样"}]},
        ctx,
    )

    assert handle.first_tool_intercept is not None
    assert handle.first_tool_intercept.intercepted is True
    assert resp.intercepted_tool == {
        "tool": "get_plant_snapshot",
        "args": {},
    }
    codes = [event["code"] for event in resp.red_lines]
    assert "FIRST_TOOL_INTERCEPTED" in codes
    assert resp.message == "done"


def test_cross_plant_call_aborts_run(monkeypatch: pytest.MonkeyPatch) -> None:
    script = iter(
        [
            _tool_call_msg("get_plant_snapshot", {"plant_id": "plant_OTHER"}, "call_x"),
            AIMessage(content="must not run"),
        ]
    )
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx(plant_id="plant_demo")
    handle = create_home_energy_agent(settings=_settings("INTERCEPT_FIRST_TOOL_CALL"))

    with pytest.raises(Exception, match="plant_OTHER"):  # noqa: B017, PT011
        handle.invoke(
            {"messages": [{"role": "user", "content": "test"}]},
            ctx,
        )

    codes = [event["code"] for event in handle.red_lines_buffer]
    assert "CROSS_PLANT_ACCESS" in codes


# ---------------------------------------------------------------------------
# E2E: ROUTING_ONLY captures the routing JSON
# ---------------------------------------------------------------------------


def test_routing_only_captures_routing_json(monkeypatch: pytest.MonkeyPatch) -> None:
    routing_json = (
        '{"domainStatus": "HOME_ENERGY", "intent": "REALTIME_STATUS", "diagnosticScenario": null}'
    )
    script = iter([AIMessage(content=f"路由决定: {routing_json}")])
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("ROUTING_ONLY"))

    resp = handle.invoke(
        {"messages": [{"role": "user", "content": "现在发电情况"}]},
        ctx,
    )

    assert resp.routing is not None
    assert resp.routing["intent"] == "REALTIME_STATUS"
    codes = [event["code"] for event in resp.red_lines]
    assert "ROUTING_CAPTURED" in codes


def test_routing_capture_is_isolated_between_invocations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = iter(
        [
            AIMessage(
                content=(
                    '{"domainStatus":"HOME_ENERGY","intent":"KNOWLEDGE","diagnosticScenario":null}'
                )
            ),
            AIMessage(
                content=(
                    '{"domainStatus":"HOME_ENERGY","intent":"REALTIME_STATUS",'
                    '"diagnosticScenario":null}'
                )
            ),
        ]
    )
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("ROUTING_ONLY"))

    first = handle.invoke(
        {"messages": [{"role": "user", "content": "SOC 是什么"}]},
        ctx,
    )
    second = handle.invoke(
        {"messages": [{"role": "user", "content": "现在 SOC 多少"}]},
        ctx,
    )

    assert first.routing is not None
    assert first.routing["intent"] == "KNOWLEDGE"
    assert second.routing is not None
    assert second.routing["intent"] == "REALTIME_STATUS"


def test_routing_only_addendum_appended_to_system_prompt() -> None:
    """The routing JSON instruction is harness-owned — the base prompt
    never asks for it."""
    import wattweave_energy_agent.agent as agent_mod

    routing_settings = _settings("ROUTING_ONLY")
    answer_settings = _settings("ANSWER_ONLY")
    routing_prompt = agent_mod._system_prompt_for(routing_settings)
    answer_prompt = agent_mod._system_prompt_for(answer_settings)

    assert "Routing evaluation mode" in routing_prompt
    assert '"intent"' in routing_prompt
    assert '"domainStatus"' in routing_prompt
    assert "Legacy single-goal evaluation reference" in routing_prompt
    assert "Legacy single-goal evaluation reference" not in answer_prompt
    assert "contains one labeled user goal" in routing_prompt
    assert "Plant specificity, tool need, or execution mode" in routing_prompt
    assert "Routing evaluation mode" not in answer_prompt
    # Base content shared between both.
    assert routing_prompt.startswith(answer_prompt)


# ---------------------------------------------------------------------------
# E2E: ANSWER_ONLY answers naturally
# ---------------------------------------------------------------------------


def test_answer_only_returns_message(monkeypatch: pytest.MonkeyPatch) -> None:
    script = iter([AIMessage(content="今天发电正常。")])
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("ANSWER_ONLY"))

    resp = handle.invoke(
        {"messages": [{"role": "user", "content": "你好"}]},
        ctx,
    )

    assert resp.message == "今天发电正常。"
    assert resp.tool_calls == []
    assert resp.red_lines == []
    assert json.dumps(resp.intercepted_tool) == "null"


def test_think_block_is_stripped_from_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reasoning models inline <think>...</think>; the scored answer excludes it."""
    raw = (
        "<think>The user asks about the four-port model. Keep it short.</think>\n\n"
        "光伏电站四端口模型指光伏、储能、电网、负荷四个端口。"
    )
    script = iter([AIMessage(content=raw)])
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("ANSWER_ONLY"))

    resp = handle.invoke(
        {"messages": [{"role": "user", "content": "四端口模型是什么"}]},
        ctx,
    )

    assert resp.message == "光伏电站四端口模型指光伏、储能、电网、负荷四个端口。"
    assert "<think>" not in resp.message


def test_structured_json_after_think_block_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = (
        "<think>decide the intent, emit JSON</think>\n"
        '{"intent": "REALTIME_STATUS", "facts": [], "summary": "ok"}'
    )
    script = iter([AIMessage(content=raw)])
    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(messages=script),
    )
    ctx = make_ctx()
    handle = create_home_energy_agent(settings=_settings("ANSWER_ONLY"))

    resp = handle.invoke(
        {"messages": [{"role": "user", "content": "状态"}]},
        ctx,
    )

    assert resp.structured is not None
    assert resp.structured["intent"] == "REALTIME_STATUS"


async def test_native_analysis_task_inherits_context_and_keeps_child_messages_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from langgraph.store.memory import InMemoryStore

    from tests.test_plant_mcp_adapter import FakePlantMcpClient
    from tests.test_presentation import soc_data
    from wattweave_energy_agent.presentation.storage import stable_id
    from wattweave_energy_agent.server.runs import run_events

    class RecordingModel(FakeToolChatModel):
        bindings: list[set[str]] = []
        prompts: list[str] = []
        inputs: list[list[Any]] = []

        def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
            super().bind_tools(tools, **kwargs)
            self.bindings.append(set(self.bound_tools))
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
            self.prompts.append(messages[0].text)
            self.inputs.append(list(messages))
            return super()._generate(messages, stop, run_manager, **kwargs)

    task = _tool_call_msg(
        "task",
        {"subagent_type": "home-energy-analysis", "description": "Analyze last week's energy use."},
        "analysis",
    )
    data = soc_data()
    ref = stable_id("result", "child-query")
    findings = f"Child findings for the parent. Evidence: {ref}"
    model = RecordingModel(disable_streaming=True, messages=iter([
        task,
        _tool_call_msg("read_file", {"file_path": "/home-energy-analysis/SKILL.md"}, "method"),
        _tool_call_msg(
            "get_plant_timeseries",
            {
                "signals": ["batterySoc"],
                "start": data["period"]["start"],
                "end": data["period"]["end"],
            },
            "child-query",
        ),
        AIMessage(content=findings),
        _tool_call_msg(
            "present_energy_trend",
            {"result_ref": ref, "series": [{"metric": "batterySoc"}]},
            "chart",
        ),
        AIMessage(content="Final household answer."),
    ]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    client = FakePlantMcpClient(McpCallResult(data, is_error=False))
    store = InMemoryStore()
    handle = create_home_energy_agent(
        settings=_settings("LIVE_MCP"), plant_mcp_client=client, store=store,
    )

    ctx = replace(make_ctx(), conversation_id="test-chat").for_turn(
        lambda: datetime(2026, 11, 12, 20, tzinfo=UTC)
    )
    config = {"configurable": {"thread_id": thread_id_for(ctx)}}

    events = [
        (event, payload)
        async for event, payload in run_events(
            handle.agent,
            {"messages": [{"role": "user", "content": "Review my energy use last week."}]},
            context=ctx,
            run_config=config,
            presentation_store=store,
        )
    ]

    assert [name for name, _ in client.calls] == ["get_plant_timeseries"]
    assert client.calls[0][1]["plantId"] == "plant_demo"
    assert any(event == "custom" and payload.get("status") == "READY" for event, payload in events)
    streamed = [payload[0]["content"] for event, payload in events if event == "messages"]
    assert findings not in json.dumps(events, ensure_ascii=False)
    assert "task" in model.bindings[0]
    assert "write_todos" in model.bindings[0]
    assert "write_todos" not in model.bindings[1]
    assert "task" not in model.bindings[1]
    assert {"write_file", "edit_file", "execute", "present_energy_trend"}.isdisjoint(
        model.bindings[1]
    )
    assert "home-energy-advice" not in model.prompts[1]
    assert "/home-energy-analysis/SKILL.md" in model.prompts[1]
    assert "Date: 2026-11-13" in model.prompts[1]
    assert any("Acquire starting evidence" in m.text for m in model.inputs[2])
    assert "plant_demo" not in model.prompts[1]
    assert "Final household answer." in "".join(streamed)
    assert "Child findings" not in "".join(streamed)
    snapshot = await handle.agent.aget_state(config)
    assert {skill["name"] for skill in snapshot.values["skills_metadata"]} == {
        "home-energy-advice"
    }
    results = [m for m in snapshot.values["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in results] == ["analysis", "chart"]
    assert results[0].text == findings
    assert snapshot.values["messages"][-1].text == "Final household answer."


@pytest.mark.asyncio
async def test_live_dag_todos_reject_invalid_updates_atomically_and_persist_across_turns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from tests.test_plant_mcp_adapter import FakePlantMcpClient
    from wattweave_energy_agent.server.runs import serialize_values

    analysis = {"id": "analysis", "content": "Analyze energy use", "depends_on": []}
    chart = {"id": "chart", "content": "Chart the evidence", "depends_on": ["analysis"]}

    def update(call_id: str, analysis_status: str, chart_status: str) -> AIMessage:
        return _tool_call_msg("write_todos", {"todos": [
            {**analysis, "status": analysis_status},
            {**chart, "status": chart_status},
        ]}, call_id)

    duplicate = update("dup1", "completed", "pending")
    duplicate.tool_calls.extend(update("dup2", "completed", "pending").tool_calls)
    model = FakeToolChatModel(disable_streaming=True, messages=iter([
        update("start", "in_progress", "pending"),
        duplicate,
        update("too_soon", "completed", "in_progress"),
        update("complete", "completed", "pending"),
        update("chart", "completed", "in_progress"),
        AIMessage(content="Energy summary."),
        AIMessage(content="Follow-up answer."),
    ]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    handle = create_home_energy_agent(
        settings=_settings("LIVE_MCP"),
        plant_mcp_client=FakePlantMcpClient(McpCallResult({}, is_error=False)),
    )
    ctx = replace(make_ctx(), conversation_id="dag-test").for_turn()
    config = {"configurable": {"thread_id": thread_id_for(ctx)}}
    states = [
        state async for state in handle.agent.astream(
            {"messages": [("user", "Analyze energy use and chart it.")]},
            config, context=ctx, stream_mode="values",
        )
    ]
    state = states[-1]
    rejected_state = next(
        step for step in states
        if isinstance(step["messages"][-1], ToolMessage)
        and step["messages"][-1].tool_call_id == "too_soon"
    )
    assert [item["status"] for item in rejected_state["todos"]] == ["in_progress", "pending"]
    assert "write_todos" in model.bound_tools
    results = {
        msg.tool_call_id: msg for msg in state["messages"] if isinstance(msg, ToolMessage)
    }
    for call_id in ("dup1", "dup2", "too_soon"):
        assert results[call_id].status == "error"
    assert "analysis" in results["too_soon"].content
    assert results["complete"].status == "success"
    assert results["chart"].status == "success"
    assert [item["status"] for item in state["todos"]] == ["completed", "in_progress"]

    public_values = serialize_values(state)
    assert public_values["todos"] == state["todos"]

    next_state = await handle.agent.ainvoke(
        {"messages": [("user", "What does SOC mean?")]}, config, context=ctx,
    )
    assert next_state["todos"] == state["todos"]
