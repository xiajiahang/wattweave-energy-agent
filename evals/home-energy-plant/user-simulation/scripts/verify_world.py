"""Read-only deterministic world checks through the real Tool Service implementation."""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path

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


def probes(clock):
    yield "context", "get_plant_context", {}
    yield "snapshot", "get_plant_snapshot", {}
    yield "configuration", "get_plant_configuration", {}
    for label, start, end in [
        ("yesterday", "2026-10-16T00:00:00+08:00", "2026-10-17T00:00:00+08:00"),
        ("august", "2026-08-01T00:00:00+08:00", "2026-09-01T00:00:00+08:00"),
        ("september", "2026-09-01T00:00:00+08:00", "2026-10-01T00:00:00+08:00"),
        ("recent_month", "2026-09-17T14:00:00+08:00", clock),
        ("today", "2026-10-17T00:00:00+08:00", clock),
        ("first_full_day", "2026-04-18T00:00:00+08:00", "2026-04-19T00:00:00+08:00"),
    ]:
        yield label, "get_plant_statistics", dict(start=start, end=end, metrics=METRICS)
    yield (
        "month_comparison",
        "get_plant_statistics",
        dict(
            start="2026-09-01T00:00:00+08:00",
            end="2026-10-01T00:00:00+08:00",
            metrics=METRICS,
            comparison=dict(
                mode="SPECIFIED_PERIOD",
                start="2026-08-01T00:00:00+08:00",
                end="2026-09-01T00:00:00+08:00",
            ),
        ),
    )
    for minutes in (1, 5, 15):
        yield (
            f"minute_{minutes}",
            "get_plant_statistics",
            dict(
                start="2026-10-15T18:00:00+08:00",
                end="2026-10-15T21:00:00+08:00",
                metrics=["loadEnergy"],
                breakdown=dict(
                    groupBy="TIME",
                    focus="TREND",
                    metric="loadEnergy",
                    granularity="MINUTE",
                    bucketMinutes=minutes,
                ),
                composition=dict(metric="loadEnergy", scope="TIME_BUCKETS"),
            ),
        )
    for group in ("DAY", "HOUR"):
        yield (
            f"trend_{group}",
            "get_plant_statistics",
            dict(
                start="2026-10-10T00:00:00+08:00",
                end="2026-10-17T00:00:00+08:00",
                metrics=["loadEnergy"],
                breakdown=dict(
                    groupBy="TIME", focus="TREND", metric="loadEnergy", granularity=group
                ),
            ),
        )
    yield (
        "distribution",
        "get_plant_statistics",
        dict(
            start="2026-10-16T00:00:00+08:00",
            end="2026-10-17T00:00:00+08:00",
            metrics=["loadEnergy"],
            breakdown=dict(groupBy="TIME_OF_DAY", focus="DISTRIBUTION", metric="loadEnergy"),
        ),
    )
    for metric in ("loadEnergy", "pvEnergy", "essChargeEnergy"):
        yield (
            f"composition_{metric}",
            "get_plant_statistics",
            dict(
                start="2026-10-16T00:00:00+08:00",
                end="2026-10-17T00:00:00+08:00",
                metrics=[metric],
                composition=dict(metric=metric, scope="PERIOD"),
            ),
        )
    for mode in ("SUMMARY", "DETAIL"):
        yield (
            f"change_{mode}",
            "get_plant_timeseries",
            dict(
                start="2026-10-15T17:00:00+08:00",
                end="2026-10-15T22:00:00+08:00",
                signals=["pvPower", "loadPower", "gridPower", "batteryPower", "batterySoc"],
                responseMode=mode,
            ),
        )
        yield (
            f"events_{mode}",
            "get_plant_events",
            dict(start="2026-10-01T00:00:00+08:00", end=clock, responseMode=mode),
        )
    for mode in ("PRICE_SERIES", "LOW_PRICE_WINDOWS"):
        yield (
            mode,
            "get_plant_statistics",
            dict(
                start="2026-10-17T00:00:00+08:00",
                end="2026-10-18T00:00:00+08:00",
                priceAnalysis=mode,
            ),
        )
    yield (
        "cost_change",
        "get_plant_statistics",
        dict(
            start="2026-09-01T00:00:00+08:00",
            end="2026-10-01T00:00:00+08:00",
            metrics=["gridImportEnergy", "importCost"],
            comparison=dict(
                mode="SPECIFIED_PERIOD",
                start="2026-08-01T00:00:00+08:00",
                end="2026-09-01T00:00:00+08:00",
            ),
            priceAnalysis="COST_CHANGE",
        ),
    )
    yield (
        "current_charge",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="ESS_NOT_CHARGING",
            time=dict(target=dict(kind="OBSERVATION", observedAt=clock)),
        ),
    )
    yield (
        "historical_charge",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="ESS_NOT_CHARGING",
            time=dict(
                target=dict(
                    kind="INTERVAL",
                    start="2026-10-12T13:00:00+08:00",
                    end="2026-10-12T14:00:00+08:00",
                )
            ),
        ),
    )
    yield (
        "historical_export",
        "diagnose_plant_behavior",
        dict(
            diagnosticType="UNEXPECTED_GRID_EXPORT",
            time=dict(
                target=dict(
                    kind="INTERVAL",
                    start="2026-10-12T13:00:00+08:00",
                    end="2026-10-12T14:00:00+08:00",
                )
            ),
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--tool-service-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(args.tool_service_root / "src"))
    from wattweave_plant_tools.auth import RequestContext
    from wattweave_plant_tools.contracts import ContractCatalog
    from wattweave_plant_tools.main import configure_engine
    from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
    from wattweave_plant_tools.service import PlantToolService

    facts = json.loads((args.data / "facts.json").read_text())
    catalog = ContractCatalog.load()
    engine = configure_engine(args.data / "plant.sqlite3")
    service = PlantToolService(
        SqlAlchemyPlantFixtureReader(engine),
        catalog,
        clock=lambda: datetime.fromisoformat(facts["clock"]),
    )
    ctx = RequestContext(
        user_id="simulation-audit",
        current_plant_id=facts["plant_id"],
        authorized_plant_ids=(facts["plant_id"],),
    )
    results = {}
    try:
        for key, name, arguments in probes(facts["clock"]):
            response = getattr(service, name)(ctx, dict(**arguments, plantId=facts["plant_id"]))
            errors = list(catalog.output_validator(name).iter_errors(response))
            if errors or "error" in response:
                raise ValueError(f"{key}: invalid tool result {response}")
            results[key] = dict(tool_name=name, arguments=arguments, result=response)
            (args.output / f"{key}.json").write_text(
                json.dumps(results[key], ensure_ascii=False, indent=2) + "\n"
            )
            print(f"{key}: valid", flush=True)
        # Independent source-integral facts, not results echoed back as expectations.
        for key, dates in [
            ("yesterday", ["2026-10-16"]),
            ("august", [d for d in facts["daily_totals"] if d.startswith("2026-08")]),
            ("september", [d for d in facts["daily_totals"] if d.startswith("2026-09")]),
            ("first_full_day", ["2026-04-18"]),
        ]:
            metrics = results[key]["result"]["metrics"]
            for metric in metrics:
                expected = sum(facts["daily_totals"][d][metric["name"]] for d in dates)
                if not math.isclose(metric["value"], expected, rel_tol=1e-8, abs_tol=0.001):
                    raise ValueError(f"{key}: {metric['name']} differs from independent integral")
        outcome = results["historical_charge"]["result"]["outcome"]
        if outcome["code"] != "SOC_UPPER_LIMIT_REACHED":
            raise ValueError(f"Historical charge target not supported: {outcome}")
        summary = dict(
            status="passed",
            probe_count=len(results),
            independent_integral_checked=True,
            data_clock=facts["clock"],
            plant_id=facts["plant_id"],
            llm_calls=0,
        )
        (args.output / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
        )
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
