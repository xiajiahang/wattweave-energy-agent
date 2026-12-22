"""Verify real local Langfuse ingestion using the application factory and fake LLM."""

import asyncio
import json
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from dotenv import dotenv_values
from langchain_core.messages import AIMessage
from langfuse import get_client

from tests.conftest import FakeToolChatModel, make_ctx
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.observability.tracing import flush_tracing, shutdown_tracing


async def main():
    env = dotenv_values(Path(__file__).with_name(".env.agent.local"))
    settings = Settings(
        _env_file=None,
        enable_tracing=True,
        tracing_provider="langfuse",
        langfuse_public_key=env["LANGFUSE_PUBLIC_KEY"],
        langfuse_secret_key=env["LANGFUSE_SECRET_KEY"],
        langfuse_base_url=env["LANGFUSE_BASE_URL"],
        model_observation_enabled=False,
        reasoning_summary="off",
    )
    marker = "local-acceptance-" + uuid4().hex
    model = FakeToolChatModel(
        messages=iter([AIMessage(content=marker + "-sync"), AIMessage(content=marker + "-async")])
    )
    with patch("wattweave_energy_agent.agent._build_model", return_value=model):
        handle = create_home_energy_agent(settings=settings)
    client = get_client(public_key=settings.langfuse_public_key)
    assert client.auth_check(), "project authentication failed"
    response = handle.invoke(
        {"messages": [{"role": "user", "content": marker + " sync"}]}, make_ctx()
    )
    assert response.message == marker + "-sync"
    chunks = [
        c
        async for c in handle.agent.astream(
            {"messages": [{"role": "user", "content": marker + " async"}]},
            context=replace(make_ctx(), conversation_id=marker).for_turn(),
            config={"configurable": {"thread_id": marker}},
            stream_mode="values",
        )
    ]
    assert chunks[-1]["messages"][-1].content == marker + "-async"
    flush_tracing()
    deadline = time.monotonic() + 120
    found = {}
    while time.monotonic() < deadline:
        observations = client.api.observations.get_many(
            limit=100, type="GENERATION", fields="core,basic,io"
        ).data
        for observation in observations:
            if marker in str(observation.input):
                assert marker in str(observation.output)
                found[observation.trace_id] = observation
        if len(found) == 2:
            break
        await asyncio.sleep(2)
    assert len(found) == 2, f"Expected 2 persisted traces, got {len(found)}"
    traces = []
    for trace_id in found:
        spans = client.api.observations.get_many(
            trace_id=trace_id, limit=100, fields="core,basic,io"
        ).data
        assert any(o.parent_observation_id is None for o in spans)
        assert any(o.type == "GENERATION" and o.parent_observation_id for o in spans)
        traces.append(
            {
                "id": trace_id,
                "observations": len(spans),
                "generations": sum(o.type == "GENERATION" for o in spans),
                "url": f"http://localhost:3100/project/wattweave-agent-local/traces/{trace_id}",
            }
        )
    report = {
        "marker": marker,
        "auth": True,
        "sync": True,
        "async_stream": True,
        "read_api": "observations-v2",
        "traces": traces,
    }
    Path(__file__).with_name("verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    shutdown_tracing()


if __name__ == "__main__":
    asyncio.run(main())
