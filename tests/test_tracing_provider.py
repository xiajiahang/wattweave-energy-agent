"""Provider selection and real callback export, without network or an LLM."""

from __future__ import annotations

import os
from dataclasses import replace
from uuid import uuid4

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from wattweave_energy_agent.config import Settings


def test_invalid_provider_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(tracing_provider="unknown")


def test_langfuse_requires_explicit_destination_and_credentials() -> None:
    from wattweave_energy_agent.observability.tracing import configure_tracing

    settings = Settings(enable_tracing=True, tracing_provider="langfuse")
    with pytest.raises(ValueError, match="LANGFUSE"):
        configure_tracing(settings)


def test_disabled_langfuse_does_not_require_credentials_or_create_client(monkeypatch) -> None:
    from wattweave_energy_agent.observability.tracing import configure_tracing

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    assert configure_tracing(Settings(enable_tracing=False, tracing_provider="langfuse")) == []
    from langsmith.utils import tracing_is_enabled

    assert not tracing_is_enabled()


@pytest.fixture
def exported_spans(monkeypatch):
    import langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    constructor = langfuse.Langfuse
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", f"pk-test-{uuid4().hex}")

    def local_client(**kwargs):
        return constructor(
            **kwargs, tracer_provider=TracerProvider(), span_exporter=exporter,
        )

    monkeypatch.setattr(langfuse, "Langfuse", local_client)
    yield exporter
    from wattweave_energy_agent.observability.tracing import shutdown_tracing

    shutdown_tracing()


def _agent(monkeypatch, replies=("hello",)):
    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.agent import create_home_energy_agent

    monkeypatch.setattr(
        "wattweave_energy_agent.agent._build_model",
        lambda settings: FakeToolChatModel(
            messages=iter([AIMessage(content=reply) for reply in replies])
        ),
    )
    return create_home_energy_agent(settings=Settings(
        enable_tracing=True, tracing_provider="langfuse", langsmith_api_key="old-key",
        langfuse_secret_key="sk-test-provider",  # noqa: S106 — synthetic SDK credential
        langfuse_base_url="http://localhost:39999",
    ))


def test_factory_langfuse_exports_model_and_preserves_existing_callbacks(
    monkeypatch, exported_spans,
) -> None:
    from tests.conftest import make_ctx
    from wattweave_energy_agent.observability.tracing import flush_tracing

    class Counter(BaseCallbackHandler):
        starts = 0

        def on_chat_model_start(self, *args, **kwargs):
            self.starts += 1

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    counter = Counter()
    handle = _agent(monkeypatch)
    response = handle.invoke(
        {"messages": [{"role": "user", "content": "hi"}]}, make_ctx(),
        {"callbacks": [counter]},
    )
    flush_tracing()
    assert response.message == "hello"
    assert counter.starts == 1
    assert os.environ["LANGSMITH_TRACING"] == "false"
    spans = exported_spans.get_finished_spans()
    generations = [
        s for s in spans if s.attributes.get("langfuse.observation.type") == "generation"
    ]
    assert len(generations) == 1
    assert len({s.context.trace_id for s in spans}) == 1


@pytest.mark.asyncio
async def test_factory_graph_stream_exports_langfuse(monkeypatch, exported_spans) -> None:
    from tests.conftest import make_ctx
    from wattweave_energy_agent.observability.tracing import flush_tracing

    handle = _agent(monkeypatch)
    chunks = [chunk async for chunk in handle.agent.astream(
        {"messages": [{"role": "user", "content": "hi"}]},
        context=replace(make_ctx(), conversation_id="stream-provider").for_turn(),
        config={"configurable": {"thread_id": "stream-provider"}},
        stream_mode="values",
    )]
    flush_tracing()
    assert chunks[-1]["messages"][-1].content == "hello"
    assert any(
        s.attributes.get("langfuse.observation.type") == "generation"
        for s in exported_spans.get_finished_spans()
    )


@pytest.mark.asyncio
async def test_shared_graph_keeps_concurrent_traces_separate(monkeypatch, exported_spans) -> None:
    import asyncio

    from tests.conftest import make_ctx
    from wattweave_energy_agent.observability.tracing import flush_tracing

    handle = _agent(monkeypatch, replies=("first", "second"))

    async def stream(thread_id):
        return [chunk async for chunk in handle.agent.astream(
            {"messages": [{"role": "user", "content": "hi"}]},
            context=replace(make_ctx(), conversation_id=thread_id).for_turn(),
            config={"configurable": {"thread_id": thread_id}}, stream_mode="values",
        )]

    await asyncio.gather(stream("concurrent-a"), stream("concurrent-b"))
    flush_tracing()
    spans = exported_spans.get_finished_spans()
    generations = [
        s for s in spans if s.attributes.get("langfuse.observation.type") == "generation"
    ]
    assert len(generations) == 2
    assert len({s.context.trace_id for s in generations}) == 2
    roots = [s for s in spans if s.parent is None]
    assert len(roots) == 2


@pytest.mark.asyncio
async def test_independent_title_model_uses_selected_provider(monkeypatch, exported_spans) -> None:
    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.observability.tracing import flush_tracing
    from wattweave_energy_agent.server.titles import generate_title
    from wattweave_energy_agent.usage_guard import ModelUsage

    monkeypatch.setattr(
        "wattweave_energy_agent.server.titles.ChatOpenAI",
        lambda **kwargs: FakeToolChatModel(messages=iter([AIMessage(content="Energy today")])),
    )
    title = await generate_title(
        Settings(
            enable_tracing=True, tracing_provider="langfuse", openai_api_key="test",
            langfuse_secret_key="synthetic-test",  # noqa: S106
            langfuse_base_url="http://localhost:39999",
        ),
        "energy?", ModelUsage(max_output_tokens=80),
    )
    flush_tracing()
    assert title == "Energy today"
    assert len([
        s for s in exported_spans.get_finished_spans()
        if s.attributes.get("langfuse.observation.type") == "generation"
    ]) == 1
