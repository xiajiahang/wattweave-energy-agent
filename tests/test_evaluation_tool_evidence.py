from types import SimpleNamespace

import pytest

from wattweave_energy_agent.evaluation.tool_evidence import EvaluationToolEvidence, replay_tool
from wattweave_energy_agent.tools.mcp_adapter import PlantMcpAdapter


class NoTransport:
    def call_tool(self, name, arguments):
        raise AssertionError("Rejected input must not reach MCP")


def test_adapter_rejection_is_recorded_and_independently_reproduced():
    client = NoTransport()
    tool = next(t for t in PlantMcpAdapter(client).build_tools()
                if t.name == "get_plant_statistics")
    capture = EvaluationToolEvidence()
    arguments = {"start": "2026-09-14T00:00:00+08:00",
                 "end": "2026-09-21T00:00:00+08:00",
                 "priceAnalysis": "LOW_PRICE_WINDOWS",
                 "metrics": ["gridImportEnergy", "importCost"]}
    tool.invoke({**arguments, "runtime": SimpleNamespace(
        context=SimpleNamespace(plant_id="test"))}, config={"callbacks": [capture]})
    observed = capture.calls[0]
    assert observed["arguments"] == arguments
    assert observed["isError"] is True
    assert observed["output"]["code"] == "INVALID_ARGUMENT"
    replay = replay_tool(client, "test", tool.name, arguments)
    assert replay["source"] == "ADAPTER"
    assert replay["output"] == observed["output"]


@pytest.mark.asyncio
async def test_async_tool_message_rejection_keeps_output_and_excludes_runtime():
    tool = next(t for t in PlantMcpAdapter(NoTransport()).build_tools()
                if t.name == "get_plant_statistics")
    capture = EvaluationToolEvidence()
    output = await tool.ainvoke({"type": "tool_call", "id": "test-call", "name": tool.name,
        "args": {"runtime": SimpleNamespace(context=SimpleNamespace(plant_id="test"))}},
        config={"callbacks": [capture]})
    assert output.status == "error"
    assert capture.calls[0]["arguments"] == {}
    assert capture.calls[0]["output"]["code"] == "INVALID_ARGUMENT"
    assert capture.calls[0]["isError"] is True
