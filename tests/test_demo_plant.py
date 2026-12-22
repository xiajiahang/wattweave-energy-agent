"""The local Plant serves synthetic data through the public v9 schemas."""

from datetime import datetime

import pytest

from scripts.demo.plant import HANDLERS, ZONE, sample
from scripts.demo.service import TOOLS, dispatch

NOW = datetime(2026, 6, 9, 12, tzinfo=ZONE)
DAY = {"start": "2026-06-08T00:00:00+08:00", "end": "2026-06-09T00:00:00+08:00"}


def call(name, **args):
    result = dispatch(name, {"plantId": "plant_demo", **args}, NOW)
    assert not result.is_error, result.structured_content
    return result.structured_content


def test_contract_and_single_plant_boundary():
    assert len(TOOLS) == 7 and HANDLERS.keys() == TOOLS.keys()
    assert call("get_plant_context")["systemSpecs"]["pvCapacityKw"] == 5
    assert call("get_plant_configuration")["strategy"] == "SELF_CONSUMPTION"
    snapshot = call("get_plant_snapshot")
    assert snapshot["components"]["ess"]["properties"]["socPercent"] == 80
    assert snapshot["components"]["grid"]["properties"]["direction"] == "EXPORTING"
    for args, code in [({}, "INVALID_ARGUMENT"), ({"plantId": "other"}, "FORBIDDEN")]:
        result = dispatch("get_plant_context", args, NOW)
        assert result.is_error and result.structured_content["code"] == code


def test_minute_balance_and_daily_totals():
    for hour in range(24):
        row = sample(NOW.replace(hour=hour))
        assert row["pvPower"] + row["batteryPower"] + row["gridPower"] == row["loadPower"]
        assert 20 <= row["batterySoc"] <= 80
    result = call(
        "get_plant_statistics",
        **DAY,
        metrics=[
            "pvEnergy",
            "loadEnergy",
            "essChargeEnergy",
            "essDischargeEnergy",
            "gridImportEnergy",
            "gridExportEnergy",
            "netCost",
        ],
        composition={"metric": "loadEnergy", "scope": "PERIOD"},
    )
    assert [m["value"] for m in result["metrics"]] == [20, 26, 6, 6, 10, 4, 4.8]
    assert sum(c["value"] for c in result["composition"]["components"]) == 26


def test_summary_detail_filters_and_time_buckets():
    detail = call("get_plant_timeseries", **DAY, signals=["batterySoc", "gridPower"])
    summary = call(
        "get_plant_timeseries", **DAY, signals=["batterySoc", "gridPower"], responseMode="SUMMARY"
    )
    assert len(detail["points"]) == 96 and "points" not in summary
    assert detail["summary"] == summary["summary"]
    assert summary["summary"]["batterySoc"]["maximum"]["value"] == 80
    assert summary["summary"]["gridPower"]["coverage"]["availableSourcePoints"] == 1440
    assert call("get_plant_events", **DAY, levels=["WARNING"])["events"] == []
    assert (
        call("get_plant_events", **DAY, responseMode="SUMMARY")["summary"]["groups"][0]["count"]
        == 1
    )
    stats = call(
        "get_plant_statistics",
        **DAY,
        metrics=["loadEnergy"],
        breakdown=dict(metric="loadEnergy", groupBy="TIME", focus="TREND", granularity="HOUR"),
        composition=dict(metric="loadEnergy", scope="TIME_BUCKETS"),
    )
    assert len(stats["composition"]["buckets"]) == 24
    assert sum(row["value"] for row in stats["breakdown"]["items"]) == 26
    comparison = call(
        "get_plant_statistics",
        **DAY,
        metrics=["pvEnergy"],
        comparison={"mode": "PREVIOUS_EQUIVALENT_PERIOD"},
    )
    assert comparison["comparison"]["metrics"][0]["difference"] == -6


@pytest.mark.parametrize(
    ("kind", "hour", "expected"),
    [
        ("ESS_NOT_CHARGING", 13, "SOC_UPPER_LIMIT_REACHED"),
        ("ESS_NOT_DISCHARGING", 23, "DISCHARGE_CUTOFF_REACHED"),
        ("UNEXPECTED_GRID_IMPORT", 1, "LOAD_EXCEEDS_LOCAL_SUPPLY"),
        ("UNEXPECTED_GRID_EXPORT", 13, "PV_SURPLUS_AFTER_LOCAL_USE"),
        ("LOW_PV_GENERATION", 1, "EXPECTED_TIME_OF_DAY"),
        ("LOW_PV_GENERATION", 11, "NO_VALID_BASELINE"),
        ("UNEXPECTED_GRID_IMPORT", 14, "PREMISE_NOT_OBSERVED"),
    ],
)
def test_diagnosis(kind, hour, expected):
    instant = NOW.replace(day=8, hour=hour)
    result = call(
        "diagnose_plant_behavior",
        diagnosticType=kind,
        time={"target": {"kind": "OBSERVATION", "observedAt": instant.isoformat()}},
    )
    assert result["outcome"]["code"] == expected
    interval = call(
        "diagnose_plant_behavior", diagnosticType=kind, time={"target": {"kind": "INTERVAL", **DAY}}
    )
    assert interval["intervalAssessment"]["keyPeriods"]


def test_unsupported_and_future_do_not_return_fabricated_values():
    for extra, code in [
        ({"metrics": ["savings"]}, "CAPABILITY_UNSUPPORTED"),
        ({"metrics": ["loadEnergy"], "end": "2030-01-01T00:00:00+08:00"}, "INVALID_ARGUMENT"),
    ]:
        result = dispatch("get_plant_statistics", {"plantId": "plant_demo", **DAY, **extra}, NOW)
        assert result.is_error and result.structured_content["code"] == code


@pytest.mark.parametrize("metric", ["pvEnergy", "loadEnergy", "essChargeEnergy"])
def test_empty_flows_keep_zero_paths(metric):
    result = call(
        "get_plant_statistics",
        start=DAY["start"],
        end="2026-06-08T04:00:00+08:00",
        metrics=[metric],
        composition={"metric": metric, "scope": "PERIOD"},
    )
    parts = result["composition"]["components"]
    assert sum(i["value"] for i in parts) == result["metrics"][0]["value"]
    if metric != "loadEnergy":
        assert all(i["sharePercent"] is None for i in parts)
