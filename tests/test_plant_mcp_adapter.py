"""Runtime-context binding and contract behavior of the Plant MCP adapter."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import make_ctx
from wattweave_energy_agent.tools.mcp_adapter import (
    McpCallResult,
    PlantMcpAdapter,
)


class FakePlantMcpClient:
    def __init__(self, result: McpCallResult) -> None:
        self.result = result
        self.calls: list[tuple[str, dict[str, object]]] = []

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        self.calls.append((name, arguments))
        return self.result

    async def acall_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        self.calls.append((name, arguments))
        return self.result


def test_live_diagnosis_description_carries_terminal_and_interval_boundaries() -> None:
    client = FakePlantMcpClient(McpCallResult({}, is_error=False))
    tool = next(t for t in PlantMcpAdapter(client).build_tools()
                if t.name == "diagnose_plant_behavior")
    # These are the result discriminants the model must interpret without a
    # separate diagnosis reference; verify the registered description, not a stub.
    for term in (
        "OBSERVATION", "INTERVAL", "baseline", "intervalAssessment", "keyPeriods",
        "PREMISE_NOT_OBSERVED", "NO_VALID_BASELINE", "DATA_INCONSISTENT",
        "DATA_INSUFFICIENT",
    ):
        assert term in tool.description


def a_snapshot_payload() -> dict[str, Any]:
    return {
        "components": {
            "pv": {
                "dataStatus": "FRESH",
                "updatedAt": "2026-09-17T10:00:00+08:00",
                "properties": {
                    "activePowerKw": 2
                }
            },
            "ess": {
                "dataStatus": "FRESH",
                "updatedAt": "2026-09-17T10:00:00+08:00",
                "properties": {
                    "activePowerKw": 0,
                    "direction": "IDLE",
                    "socPercent": 50
                }
            },
            "grid": {
                "dataStatus": "FRESH",
                "updatedAt": "2026-09-17T10:00:00+08:00",
                "properties": {
                    "activePowerKw": 1,
                    "direction": "EXPORTING"
                }
            },
            "load": {
                "dataStatus": "FRESH",
                "updatedAt": "2026-09-17T10:00:00+08:00",
                "properties": {
                    "activePowerKw": 1
                }
            }
        },
        "energyFlow": {
            "status": "AVAILABLE",
            "updatedAt": "2026-09-17T10:00:00+08:00",
            "paths": [
                {
                    "from": "PV",
                    "to": "LOAD",
                    "powerKw": 1
                },
                {
                    "from": "PV",
                    "to": "GRID",
                    "powerKw": 1
                }
            ]
        }
    }


def a_snapshot_tool(client: FakePlantMcpClient) -> Any:
    return next(
        tool
        for tool in PlantMcpAdapter(client).build_tools()
        if tool.name == "get_plant_snapshot"
    )


def a_runtime(plant_id: str = "plant-authorized") -> SimpleNamespace:
    """Mimic the ToolNode-injected runtime carrying the gateway context."""
    return SimpleNamespace(context=make_ctx(plant_id=plant_id))


def test_context_binds_identity_without_returning_internal_metadata() -> None:
    profile = {
        "name": "My home", "timezone": "Europe/Berlin", "currency": "EUR",
        "systemSpecs": {"pvCapacityKw": 6, "essPowerKw": 5, "batteryCapacityKwh": 10},
    }
    client = FakePlantMcpClient(McpCallResult(profile, is_error=False))
    tool = next(
        tool for tool in PlantMcpAdapter(client).build_tools() if tool.name == "get_plant_context"
    )
    assert tool.invoke({"runtime": a_runtime()}) == profile
    assert client.calls == [("get_plant_context", {"plantId": "plant-authorized"})]
    client.result = McpCallResult({**profile, "plantId": "plant-authorized"}, is_error=False)
    assert json.loads(tool.invoke({"runtime": a_runtime()}))["code"] == "CONTRACT_MISMATCH"


@pytest.mark.asyncio
async def test_async_tool_injects_runtime_plant_id() -> None:
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    tool = a_snapshot_tool(client)

    served = await tool.ainvoke({"runtime": a_runtime()})

    assert served == a_snapshot_payload()
    assert client.calls == [
        (
            "get_plant_snapshot",
            {"plantId": "plant-authorized"},
        )
    ]


def test_sync_tool_injects_runtime_plant_id() -> None:
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    tool = a_snapshot_tool(client)

    assert tool.invoke({"runtime": a_runtime()}) == a_snapshot_payload()
    assert client.calls == [("get_plant_snapshot", {"plantId": "plant-authorized"})]


@pytest.mark.parametrize("identity", [{"plantId": "other"}, {"plant_id": "other"}])
def test_model_supplied_plant_identity_is_rejected(identity: dict[str, str]) -> None:
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    tool = a_snapshot_tool(client)

    failure = json.loads(tool.invoke({**identity, "runtime": a_runtime()}))
    assert failure["code"] == "INVALID_ARGUMENT"
    assert client.calls == []


def test_missing_runtime_context_prevents_mcp_call() -> None:
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    tool = a_snapshot_tool(client)

    failure = json.loads(tool.invoke({}))
    assert failure["code"] == "NO_CURRENT_PLANT"
    assert client.calls == []


def test_runtime_without_plant_context_prevents_mcp_call() -> None:
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    tool = a_snapshot_tool(client)

    failure = json.loads(tool.invoke({"runtime": SimpleNamespace(context=None)}))
    assert failure["code"] == "NO_CURRENT_PLANT"
    assert client.calls == []


def test_v3_tool_error_is_a_bounded_tool_failure() -> None:
    error = {
        "code": "DATA_UNAVAILABLE",
        "message": "No Plant snapshot is available for this Plant.",
        "retryable": False,
    }
    client = FakePlantMcpClient(McpCallResult(error, is_error=True))
    tool = a_snapshot_tool(client)

    failure = json.loads(tool.invoke({"runtime": a_runtime()}))
    assert failure == {"code": error["code"], "message": error["message"]}
    assert client.calls == [("get_plant_snapshot", {"plantId": "plant-authorized"})]


def test_model_visible_schemas_are_normative_and_hide_plant_identity() -> None:
    tools = PlantMcpAdapter(
        FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    ).build_tools()

    assert len(tools) == 7
    assert {tool.name for tool in tools} >= {"diagnose_plant_behavior"}
    for tool in tools:
        model_schema = json.dumps(tool.get_input_jsonschema(), sort_keys=True)
        assert "plantId" not in model_schema
        assert "plant_id" not in model_schema
        assert "runtime" not in model_schema


def test_adapter_accepts_v6_contract_and_exposes_replacement_tools() -> None:
    tools = PlantMcpAdapter(
        FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    ).build_tools()
    names = {tool.name for tool in tools}
    assert "get_plant_configuration" in names
    assert "get_plant_timeseries" in names
    assert "get_plant_properties" not in names
    assert "get_plant_property_history" not in names
