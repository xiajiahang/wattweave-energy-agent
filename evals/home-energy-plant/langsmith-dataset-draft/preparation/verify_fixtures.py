"""Check fixture truth against real Tool Service projections, without LLM calls."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from wattweave_plant_tools.auth import RequestContext
from wattweave_plant_tools.contracts import ContractCatalog
from wattweave_plant_tools.main import configure_engine
from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
from wattweave_plant_tools.service import PlantToolService

DAY = "2026-10-03T00:00:00+08:00"
YESTERDAY = "2026-10-02T00:00:00+08:00"
BEFORE = "2026-10-01T00:00:00+08:00"
WEEK = ("2026-09-21T00:00:00+08:00", "2026-09-28T00:00:00+08:00")
MONTH = ("2026-09-01T00:00:00+08:00", "2026-10-01T00:00:00+08:00")
METRICS = [
    "pvEnergy",
    "loadEnergy",
    "gridImportEnergy",
    "gridExportEnergy",
    "essChargeEnergy",
    "essDischargeEnergy",
    "importCost",
    "exportRevenue",
    "netCost",
    "savings",
]
SIGNALS = ["pvPower", "loadPower", "gridPower", "batteryPower", "batterySoc"]


def probes():
    items = {}

    def add(key, tool, args):
        items[key] = {"tool_name": tool, "arguments": args}

    for tool in ("get_plant_context", "get_plant_snapshot", "get_plant_configuration"):
        add(tool, tool, {})
    for label, (start, end) in {
        "yesterday": (YESTERDAY, DAY),
        "last_week": WEEK,
        "last_month": MONTH,
        "recent_seven_days": ("2026-09-27T00:00:00+08:00", "2026-10-03T19:30:00+08:00"),
        "expanded_month": ("2026-08-01T00:00:00+08:00", "2026-09-01T00:00:00+08:00"),
    }.items():
        add(label + "_totals", "get_plant_statistics", dict(start=start, end=end, metrics=METRICS))
    add(
        "yesterday_hour",
        "get_plant_statistics",
        dict(
            start=YESTERDAY,
            end=DAY,
            metrics=["loadEnergy"],
            breakdown=dict(groupBy="TIME", focus="TREND", metric="loadEnergy", granularity="HOUR"),
        ),
    )
    for group in ("TIME_OF_DAY", "DAY"):
        add(
            "yesterday_" + group.lower(),
            "get_plant_statistics",
            dict(
                start=YESTERDAY,
                end=DAY,
                metrics=["loadEnergy"],
                breakdown=dict(groupBy=group, focus="DISTRIBUTION", metric="loadEnergy"),
            ),
        )
    for name, metric in [("pvEnergy", "pvEnergy"), ("gridImportEnergy", "gridImportEnergy")]:
        for mode in ("SPECIFIED_PERIOD", "PREVIOUS_EQUIVALENT_PERIOD"):
            comparison = {"mode": mode}
            if mode == "SPECIFIED_PERIOD":
                comparison.update(start=BEFORE, end=YESTERDAY)
            add(
                "compare_" + name + "_" + mode,
                "get_plant_statistics",
                dict(start=YESTERDAY, end=DAY, metrics=[metric], comparison=comparison),
            )
    add(
        "load_composition",
        "get_plant_statistics",
        dict(
            start=YESTERDAY,
            end=DAY,
            metrics=["loadEnergy"],
            composition={"metric": "loadEnergy", "scope": "PERIOD"},
        ),
    )
    for granularity in ("DAY", "HOUR"):
        add(
            "recent_seven_days_" + granularity.lower(),
            "get_plant_statistics",
            dict(
                start="2026-09-27T00:00:00+08:00",
                end="2026-10-03T19:30:00+08:00",
                metrics=["pvEnergy", "gridExportEnergy", "loadEnergy"],
                breakdown=dict(
                    groupBy="TIME",
                    focus="TREND",
                    metric="gridExportEnergy",
                    granularity=granularity,
                ),
            ),
        )
        add(
            "week_" + granularity.lower(),
            "get_plant_statistics",
            dict(
                start=WEEK[0],
                end=WEEK[1],
                metrics=["pvEnergy", "gridExportEnergy", "loadEnergy"],
                breakdown=dict(
                    groupBy="TIME",
                    focus="TREND",
                    metric="gridExportEnergy",
                    granularity=granularity,
                ),
            ),
        )
    for minutes in (1, 5, 15):
        for composition in (False, True):
            args = dict(
                start="2026-10-02T19:00:00+08:00",
                end="2026-10-02T20:00:00+08:00",
                metrics=["loadEnergy"],
                breakdown=dict(
                    groupBy="TIME",
                    focus="TREND",
                    metric="loadEnergy",
                    granularity="MINUTE",
                    bucketMinutes=minutes,
                ),
            )
            if composition:
                args["composition"] = {"metric": "loadEnergy", "scope": "TIME_BUCKETS"}
            add(
                "minute_" + str(minutes) + ("_composition" if composition else ""),
                "get_plant_statistics",
                args,
            )
    for date in ("2026-10-03", "2026-10-04"):
        for mode in ("PRICE_SERIES", "LOW_PRICE_WINDOWS"):
            add(
                date + "_" + mode,
                "get_plant_statistics",
                dict(
                    start=date + "T00:00:00+08:00",
                    end=(
                        datetime.fromisoformat(date + "T00:00:00+08:00")
                        + __import__("datetime").timedelta(days=1)
                    ).isoformat(),
                    priceAnalysis=mode,
                ),
            )
    for a, b in ((10, 17), (10, 19)):
        for mode in ("LOW_PRICE_WINDOWS", "PRICE_SERIES"):
            add(
                f"tomorrow_feasible_{a}_{b}_{mode}",
                "get_plant_statistics",
                dict(
                    start=f"2026-10-04T{a:02d}:00:00+08:00",
                    end=f"2026-10-04T{b:02d}:00:00+08:00",
                    priceAnalysis=mode,
                ),
            )
    add(
        "last_week_cost_change",
        "get_plant_statistics",
        dict(
            start=WEEK[0],
            end=WEEK[1],
            metrics=["gridImportEnergy", "importCost"],
            priceAnalysis="COST_CHANGE",
            comparison={"mode": "PREVIOUS_EQUIVALENT_PERIOD"},
        ),
    )
    for label, (start, end) in {
        "load_change": ("2026-10-02T19:00:00+08:00", "2026-10-02T21:00:00+08:00"),
        "expanded_day": (YESTERDAY, DAY),
        "expanded_seven_days": ("2026-09-26T19:30:00+08:00", "2026-10-03T19:30:00+08:00"),
    }.items():
        for mode in ("SUMMARY", "DETAIL"):
            add(
                label + "_" + mode,
                "get_plant_timeseries",
                dict(start=start, end=end, signals=SIGNALS, responseMode=mode),
            )
    for label, (start, end) in {
        "events_yesterday": (YESTERDAY, DAY),
        "events_current": (DAY, "2026-10-03T19:30:00+08:00"),
        "events_expanded": ("2026-09-03T19:30:00+08:00", "2026-10-03T19:30:00+08:00"),
    }.items():
        for mode in ("SUMMARY", "DETAIL"):
            add(
                label + "_" + mode,
                "get_plant_events",
                dict(start=start, end=end, subjects=["ESS"], responseMode=mode),
            )
    for key, kind, start, end in [
        (
            "diagnosis_no_discharge",
            "ESS_NOT_DISCHARGING",
            "2026-10-02T19:00:00+08:00",
            "2026-10-02T22:00:00+08:00",
        ),
        (
            "diagnosis_export",
            "UNEXPECTED_GRID_EXPORT",
            "2026-10-02T13:00:00+08:00",
            "2026-10-02T15:00:00+08:00",
        ),
    ]:
        add(
            key,
            "diagnose_plant_behavior",
            dict(
                diagnosticType=kind,
                time={"target": {"kind": "INTERVAL", "start": start, "end": end}},
            ),
        )
    add(
        "diagnosis_pv",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="LOW_PV_GENERATION",
            time={
                "target": {"kind": "INTERVAL", "start": YESTERDAY, "end": DAY},
                "baseline": {"start": BEFORE, "end": YESTERDAY},
            },
        ),
    )
    add(
        "diagnosis_no_charge",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="ESS_NOT_CHARGING",
            time={"target": {"kind": "OBSERVATION", "observedAt": "2026-10-03T19:30:00+08:00"}},
        ),
    )
    add(
        "diagnosis_import",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="UNEXPECTED_GRID_IMPORT",
            time={"target": {"kind": "OBSERVATION", "observedAt": "2026-10-03T19:30:00+08:00"}},
        ),
    )
    return items


def verify(root, database):
    profiles = (
        json.loads((root / "profiles.json").read_text())
        if (root / "profiles.json").exists()
        else {
            p.parent.name: json.loads(p.read_text())
            for p in (root / "profiles").glob("*/environment.json")
        }
    )
    matrix = probes()
    reports = {}
    # Extensive mode checks run once on shared source; profile-specific evidence separately.
    for profile, environment in profiles.items():
        engine = configure_engine(Path(environment.get("database_path", str(database))))
        raw = json.loads(gzip.decompress(Path(environment["scenario_path"]).read_bytes()))
        ledger = raw["given"]["statistics"][0]["intervalPoints"]
        ctx = RequestContext(
            user_id="eval-preparation",
            current_plant_id=environment["plant_id"],
            authorized_plant_ids=(environment["plant_id"],),
        )
        anchor = datetime.fromisoformat(environment["clock"])
        service = PlantToolService(
            SqlAlchemyPlantFixtureReader(engine),
            ContractCatalog.load(),
            clock=lambda anchor=anchor: anchor,
        )
        keys = (
            list(matrix)
            if profile == "general"
            else [
                "get_plant_context",
                "get_plant_snapshot",
                "get_plant_configuration",
                "events_current_SUMMARY",
                "events_current_DETAIL",
                "events_yesterday_DETAIL",
            ]
        )
        if profile == "no_charge":
            keys.append("diagnosis_no_charge")
        if profile == "grid_import":
            keys.append("diagnosis_import")
        records = []
        for key in keys:
            probe = matrix[key]
            args = {**probe["arguments"], "plantId": environment["plant_id"]}
            record = {"probe_id": key, **probe}
            try:
                result = getattr(service, probe["tool_name"])(ctx, args)
                record.update(status="verified", result=result)
                if probe["tool_name"] == "get_plant_snapshot":
                    expected = raw["given"]["snapshots"][0]["snapshot"]
                    for component, power in [
                        ("pv", "pvActivePowerKw"),
                        ("load", "loadActivePowerKw"),
                        ("ess", "essActivePowerKw"),
                        ("grid", "gridActivePowerKw"),
                    ]:
                        actual = result["components"][component]
                        assert actual["dataStatus"] == "FRESH"
                        assert datetime.fromisoformat(
                            actual["updatedAt"]
                        ) == datetime.fromisoformat(environment["clock"])
                        assert actual["properties"]["activePowerKw"] == expected["power"][power]
                    assert (
                        result["components"]["ess"]["properties"]["socPercent"]
                        == expected["battery"]["socPercent"]
                    )
                if probe["tool_name"] == "get_plant_configuration":
                    assert result == raw["given"]["properties"]["propertyGroups"]["CONFIGURATION"]

                if probe["tool_name"] == "get_plant_statistics" and "priceAnalysis" not in args:
                    start, end = result["period"]["start"], result["period"]["end"]
                    # Parse instants because Service normalizes periods to UTC.
                    lo, hi = datetime.fromisoformat(start), datetime.fromisoformat(end)
                    rows = [r for r in ledger if lo <= datetime.fromisoformat(r["start"]) < hi]
                    for metric in result["metrics"]:
                        expected = sum(r["values"][metric["name"]] for r in rows)
                        assert math.isclose(
                            metric["value"], expected, rel_tol=1e-8, abs_tol=1e-6
                        ), (key, metric, expected)
                    if "composition" in result and result["composition"]["scope"] == "PERIOD":
                        assert result["composition"]["status"] == "READY"
                        assert math.isclose(
                            sum(c["value"] for c in result["composition"]["components"]),
                            result["composition"]["totalValue"],
                            abs_tol=1e-6,
                        )
                    if "breakdown" in result and result["breakdown"]["focus"] == "TREND":
                        values = [x.get("value") for x in result["breakdown"]["items"]]
                        assert all(v is not None for v in values)
                        target = args["breakdown"]["metric"]
                        expected = sum(r["values"][target] for r in rows)
                        assert math.isclose(sum(values), expected, rel_tol=1e-8, abs_tol=1e-6), (
                            key,
                            "bucket total mismatch",
                        )
                if key == "diagnosis_no_discharge":
                    assert result["outcome"]["code"] == "SCHEDULE_NOT_ACTIVE", result
                if key == "diagnosis_export":
                    assert result["outcome"]["code"] == "PV_SURPLUS_AFTER_LOCAL_USE", result
                if key == "diagnosis_no_charge" and profile == "no_charge":
                    assert result["outcome"]["code"] == "NO_SURPLUS_ENERGY", result
                if key == "diagnosis_import" and profile == "grid_import":
                    assert result["outcome"]["code"] == "LOAD_EXCEEDS_LOCAL_SUPPLY", result
            except Exception as error:
                record.update(status="failed", error_type=type(error).__name__, error=str(error))
                print("FAILED", profile, key, type(error).__name__, str(error)[:160], flush=True)
            records.append(record)
        path = root / "profiles" / profile / "tool-verification.json"
        path.write_text(
            json.dumps({"profile": profile, "checks": records}, ensure_ascii=False, indent=2) + "\n"
        )
        reports[profile] = {
            "verified": sum(r["status"] == "verified" for r in records),
            "failed": [r["probe_id"] for r in records if r["status"] != "verified"],
            "evidence_path": str(path),
            "evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        print(
            profile,
            reports[profile]["verified"],
            "verified",
            reports[profile]["failed"],
            flush=True,
        )
        engine.dispose()
    (root / "verification-summary.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    verify(args.out.resolve(), args.database.resolve())
