"""Agent-visible latest-point schema rejects ambiguous or leaked data."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tests.test_plant_mcp_adapter import (
    FakePlantMcpClient,
    a_runtime,
    a_snapshot_payload,
    a_snapshot_tool,
)
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult


def validator():
    schema = json.loads(
        (
            Path(__file__).parents[1]
            / "shared/home-energy/assets/canonical-plant-schema.json"
        ).read_text()
    )
    return Draft202012Validator(schema, format_checker=FormatChecker())


def test_snapshot_accepts_separate_last_record_without_expiring_other_groups():
    payload = a_snapshot_payload()
    payload["components"]["pv"]["dataStatus"] = "STALE"
    payload["components"]["pv"]["updatedAt"] = "2026-09-17T09:00:00+08:00"
    payload["energyFlow"] = {"status": "UNAVAILABLE", "updatedAt": None, "paths": []}
    validator().validate(payload)


@pytest.mark.parametrize(
    "case",
    [
        "negative_power",
        "missing_time",
        "fresh_null",
        "unavailable_value",
        "extra_point",
        "identity",
        "old_quality",
        "partial_empty",
        "unavailable_paths",
    ],
)
def test_invalid_snapshot_claims_are_rejected(case):
    payload = deepcopy(a_snapshot_payload())
    pv = payload["components"]["pv"]
    if case == "negative_power":
        pv["properties"]["activePowerKw"] = -1
    elif case == "missing_time":
        pv["updatedAt"] = None
    elif case == "fresh_null":
        pv["properties"]["activePowerKw"] = None
    elif case == "unavailable_value":
        pv.update(dataStatus="UNAVAILABLE", updatedAt=None)
    elif case == "extra_point":
        pv["properties"]["unknownPoint"] = 1
    elif case == "identity":
        payload["plantId"] = "internal"
    elif case == "old_quality":
        payload["quality"] = {"status": "GOOD"}
    elif case == "partial_empty":
        payload["energyFlow"].update(status="PARTIAL", paths=[])
    elif case == "unavailable_paths":
        payload["energyFlow"].update(status="UNAVAILABLE", updatedAt=None)
    assert list(validator().iter_errors(payload))


def test_no_record_is_null_not_zero():
    payload = a_snapshot_payload()
    payload["components"]["pv"] = {
        "dataStatus": "UNAVAILABLE",
        "updatedAt": None,
        "properties": {"activePowerKw": None},
    }
    payload["energyFlow"] = {"status": "UNAVAILABLE", "updatedAt": None, "paths": []}
    validator().validate(payload)


def test_adapter_rejects_model_selected_freshness_without_calling_service():
    client = FakePlantMcpClient(McpCallResult(a_snapshot_payload(), is_error=False))
    result = a_snapshot_tool(client).invoke({"maxAgeSeconds": 60, "runtime": a_runtime()})
    assert json.loads(result)["code"] == "INVALID_ARGUMENT"
    assert client.calls == []
