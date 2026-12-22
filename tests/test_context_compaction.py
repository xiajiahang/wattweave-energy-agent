"""Configured middleware runs once and preserves retrievable conversation history."""

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.store.memory import InMemoryStore
from pydantic import ValidationError

from tests.conftest import FakeToolChatModel
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace, thread_id_for
from wattweave_energy_agent.context_compaction import load_summary_prompt


def test_compaction_settings_environment_and_validation(monkeypatch) -> None:
    defaults = Settings(_env_file=None)
    assert (
        defaults.tool_token_limit_before_evict,
        defaults.summary_trigger_tokens,
        defaults.summary_keep_messages,
        defaults.summary_input_token_limit,
    ) == (10000, 32000, 6, None)
    monkeypatch.setenv("WATTWEAVE_AGENT_SUMMARY_INPUT_TOKEN_LIMIT", "none")
    assert Settings(_env_file=None).summary_input_token_limit is None
    monkeypatch.setenv("WATTWEAVE_AGENT_SUMMARY_INPUT_TOKEN_LIMIT", "16000")
    assert Settings(_env_file=None).summary_input_token_limit == 16000
    for name in (
        "WATTWEAVE_AGENT_TOOL_TOKEN_LIMIT_BEFORE_EVICT",
        "WATTWEAVE_AGENT_SUMMARY_TRIGGER_TOKENS",
        "WATTWEAVE_AGENT_SUMMARY_KEEP_MESSAGES",
        "WATTWEAVE_AGENT_SUMMARY_INPUT_TOKEN_LIMIT",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{name: 0})


def test_summary_template_is_separate_and_invalid_assets_fail(tmp_path: Path) -> None:
    settings = Settings(_env_file=None)
    prompt = load_summary_prompt(settings.summary_prompt_path)
    assert "Version:" not in prompt and not prompt.startswith("#")
    assert "minimum sufficient context" in prompt
    assert "<messages>\nhistory\n</messages>" in prompt.format(messages="history")
    missing = tmp_path / "summary.md"
    with pytest.raises(RuntimeError, match="cannot be read"):
        load_summary_prompt(missing)
    for content in ("", "No placeholder", "<messages>\n{messages}\n</messages>\n{unknown}"):
        missing.write_text(content)
        with pytest.raises(RuntimeError):
            load_summary_prompt(missing)


def _configured_agent(monkeypatch, settings, model, store):
    import deepagents.graph

    captured = {}
    original = deepagents.graph.create_agent

    def capture(*args, **kwargs):
        captured.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(deepagents.graph, "create_agent", capture)
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    return create_home_energy_agent(settings=settings, store=store), captured


def test_default_middleware_replaced_once_with_read_only_permissions(monkeypatch) -> None:
    model = FakeToolChatModel(messages=iter([AIMessage(content="done")]))
    handle, assembled = _configured_agent(
        monkeypatch, Settings(_env_file=None), model, InMemoryStore()
    )
    files = [mw for mw in assembled["middleware"] if mw.name == "FilesystemMiddleware"]
    summaries = [mw for mw in assembled["middleware"] if mw.name == "SummarizationMiddleware"]
    assert len(files) == len(summaries) == 1
    assert files[0]._tool_token_limit_before_evict == 10000
    summary = summaries[0]
    assert summary._lc_helper.trim_tokens_to_summarize is None
    assert summary._should_summarize([HumanMessage(content="hello")], 31999) is False
    assert summary._should_summarize([HumanMessage(content="hello")], 32000) is True
    messages = [HumanMessage(content=str(i)) for i in range(10)]
    cutoff = summary._determine_cutoff_index(messages)
    assert len(messages[cutoff:]) == 6
    assert summary._lc_helper._trim_messages_for_summary(messages) == messages
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="config")
    handle.invoke({"messages": [HumanMessage(content="hello")]}, ctx)
    assert {"read_file", "ls", "glob", "grep"} <= set(model.bound_tools)
    assert not {"write_file", "edit_file", "delete", "execute", "task"} & set(model.bound_tools)
    system = assembled["system_prompt"]
    assert "Summarize the earlier conversation" not in str(system)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_real_summary_trigger_archives_and_reads_history(monkeypatch, asynchronous) -> None:
    import asyncio

    from deepagents.middleware.summarization import SUMMARIZATION_EVENT_KEY

    read_request = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "read_file",
                "args": {},
                "id": "history-read",
            }
        ],
    )
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(content="User prefers short answers; the older SOC query is complete."),
                AIMessage(content="continued"),
                read_request,
                AIMessage(content="history recovered"),
            ]
        )
    )
    observed = []
    original = FakeToolChatModel._generate

    def record(self, messages, *args, **kwargs):
        observed.append(messages)
        return original(self, messages, *args, **kwargs)

    monkeypatch.setattr(FakeToolChatModel, "_generate", record)
    settings = Settings(
        _env_file=None,
        WATTWEAVE_AGENT_SUMMARY_TRIGGER_TOKENS=20000,
        WATTWEAVE_AGENT_SUMMARY_KEEP_MESSAGES=2,
    )
    store = InMemoryStore()
    handle, assembled = _configured_agent(monkeypatch, settings, model, store)
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="summary")
    config = {"configurable": {"thread_id": thread_id_for(ctx)}}
    messages = [
        HumanMessage(content="EARLY_CONSTRAINT: short answers. " + "older evidence " * 7000),
        AIMessage(content="older query completed"),
        HumanMessage(content="recent question"),
        AIMessage(content="recent answer"),
        HumanMessage(content="continue"),
    ]

    async def run_async():
        return await handle.agent.ainvoke(
            {"messages": messages}, config=config, context=ctx.for_turn(), durability="sync"
        )

    if asynchronous:
        asyncio.run(run_async())
    else:
        handle.agent.invoke(
            {"messages": messages}, config=config, context=ctx.for_turn(), durability="sync"
        )
    state = handle.agent.get_state(config).values
    assert SUMMARIZATION_EVENT_KEY in state
    histories = store.search(artifact_namespace(ctx))
    history = next(item for item in histories if "/conversation_history/" in item.key)
    assert "EARLY_CONSTRAINT" in history.value["content"]
    prompt = load_summary_prompt(settings.summary_prompt_path)
    assert any(
        "minimum sufficient context" in str(batch[0].content)
        and "EARLY_CONSTRAINT" in str(batch[0].content)
        for batch in observed
    )
    assert any(
        "User prefers short answers" in str(batch) and history.key in str(batch)
        for batch in observed
    )
    # Read the framework-generated history through the actual model file tool.
    evidence_line = next(
        i
        for i, line in enumerate(history.value["content"].splitlines())
        if "EARLY_CONSTRAINT" in line
    )
    read_request.tool_calls[0]["args"] = {
        "file_path": history.key,
        "offset": evidence_line,
        "limit": 1,
    }
    handle.agent.invoke(
        {"messages": [HumanMessage(content="read archived history")]},
        config=config,
        context=ctx.for_turn(),
        durability="sync",
    )
    replies = handle.agent.get_state(config).values["messages"]
    assert any(isinstance(m, ToolMessage) and "EARLY_CONSTRAINT" in str(m.content) for m in replies)
    assert (
        prompt
        == next(
            mw for mw in assembled["middleware"] if mw.name == "SummarizationMiddleware"
        )._lc_helper.summary_prompt
    )


@pytest.mark.asyncio
async def test_triggered_summary_is_hidden_from_http_stream(monkeypatch) -> None:
    from wattweave_energy_agent.server.runs import run_events

    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(content="INTERNAL_COMPACTION_ONLY"),
                AIMessage(content="visible answer"),
            ]
        )
    )
    settings = Settings(
        _env_file=None,
        WATTWEAVE_AGENT_SUMMARY_TRIGGER_TOKENS=20000,
        WATTWEAVE_AGENT_SUMMARY_KEEP_MESSAGES=2,
    )
    handle, _ = _configured_agent(monkeypatch, settings, model, InMemoryStore())
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="summary-stream")
    events = [
        item
        async for item in run_events(
            handle.agent,
            {
                "messages": [
                    HumanMessage(content="old evidence " * 14000),
                    AIMessage(content="old answer"),
                    HumanMessage(content="continue"),
                ]
            },
            context=ctx.for_turn(),
            run_config={"configurable": {"thread_id": thread_id_for(ctx)}},
        )
    ]
    assert not any(name == "error" for name, _ in events)
    assert "INTERNAL_COMPACTION_ONLY" not in str(events)
    assert "visible answer" in str(events)
    assert (
        handle.agent.get_state({"configurable": {"thread_id": thread_id_for(ctx)}}).values.get(
            "_summarization_event"
        )
        is not None
    )
