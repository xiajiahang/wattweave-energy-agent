"""Isolated browser gate: the real graph/server/SDK with a scripted model."""

import asyncio
import time
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langgraph.store.memory import InMemoryStore

from tests.test_presentation import StreamingToolModel, soc_data
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.presentation.storage import stable_id
from wattweave_energy_agent.server.app import create_app
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult


class DemoStreamingModel(StreamingToolModel):
    def _stream(self, *args, **kwargs):
        for chunk in super()._stream(*args, **kwargs):
            if chunk.message.tool_calls:
                yield chunk
                continue
            from langchain_core.messages import AIMessageChunk
            from langchain_core.outputs import ChatGenerationChunk

            text = chunk.message.content
            for offset in range(0, len(text), 3):
                time.sleep(0.4)
                yield ChatGenerationChunk(
                    message=AIMessageChunk(
                        id=chunk.message.id,
                        content=text[offset : offset + 3],
                        chunk_position="last" if offset + 3 >= len(text) else None,
                    )
                )


def composition_data():
    return {
        "period": soc_data()["period"],
        "metrics": [{"name": "loadEnergy", "value": 6, "unit": "kWh"}],
        "composition": {
            "scope": "PERIOD",
            "metric": "loadEnergy",
            "status": "READY",
            "unit": "kWh",
            "totalValue": 6,
            "components": [
                {"from": source, "to": "LOAD", "value": value, "sharePercent": share}
                for source, value, share in [
                    ("PV", 0, 0),
                    ("GRID", 2, 100 / 3),
                    ("ESS", 4, 200 / 3),
                ]
            ],
        },
    }


class DemoClient:
    def call_tool(self, name, arguments):
        return McpCallResult(
            soc_data() if name == "get_plant_timeseries" else composition_data(), False
        )

    async def acall_tool(self, name, arguments):
        return self.call_tool(name, arguments)


def script():
    i = 0
    while True:
        i += 1
        q = f"q-{i}"
        stats = f"stats-{i}"
        period = soc_data()["period"]
        yield AIMessage(
            id=f"query-{i}",
            content="取数过程",
            tool_calls=[
                dict(
                    name="get_plant_timeseries",
                    args=dict(signals=["batterySoc"], start=period["start"], end=period["end"]),
                    id=q,
                ),
                dict(
                    name="get_plant_statistics",
                    args=dict(
                        metrics=["loadEnergy"],
                        composition={"metric": "loadEnergy", "scope": "PERIOD"},
                        start=period["start"],
                        end=period["end"],
                    ),
                    id=stats,
                ),
            ],
        )
        yield AIMessage(
            id=f"intro-{i}",
            content="SOC 从 80% 降至 40%，家庭用电为 6 kWh。",
            tool_calls=[
                dict(
                    name="present_energy_trend",
                    args=dict(
                        result_ref=stable_id("result", q), series=[dict(metric="batterySoc")]
                    ),
                    id=f"p1-{i}",
                ),
                dict(
                    name="present_energy_trend",
                    args=dict(
                        result_ref=stable_id("result", q), series=[dict(metric="batterySoc")]
                    ),
                    id=f"p2-{i}",
                ),
                dict(
                    name="present_energy_composition",
                    args=dict(result_ref=stable_id("result", stats)),
                    id=f"p3-{i}",
                ),
            ],
        )
        yield AIMessage(id=f"end-{i}", content="主要下降发生在晚间。")


settings = Settings(
    _env_file=None,
    WATTWEAVE_AGENT_HARNESS_MODE="LIVE_MCP",
    WATTWEAVE_AGENT_DEV_USER_ID="dev-user",
    WATTWEAVE_AGENT_DEV_AUTH_TOKEN="dev-token",  # noqa: S106 -- isolated browser fixture
    WATTWEAVE_AGENT_ENABLE_TRACING=False,
)


class DemoStore(InMemoryStore):
    async def aput(self, ns, key, value, **kwargs):
        if len(ns) > 1 and ns[1] == "presentation-components":
            event = value.get("event", {})
            if event.get("status") == "READY" and event.get("order", 0) >= 2:
                await asyncio.sleep(0.8)
        return await super().aput(ns, key, value, **kwargs)


store = DemoStore()
with patch(
    "wattweave_energy_agent.agent._build_model", return_value=DemoStreamingModel(messages=script())
):
    handle = create_home_energy_agent(settings=settings, plant_mcp_client=DemoClient(), store=store)
app = create_app(runner=handle.agent, settings=settings)
app.state.artifact_store = store
app.state.checkpointer = handle.agent.checkpointer
