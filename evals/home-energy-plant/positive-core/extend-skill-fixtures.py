"""Reproducible additive query coverage for the synthetic Skill households.

Existing energy buckets are the source; no Agent answer or recommendation is
used. Historical power is hourly average power, not a measured instant.
"""

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SIGNALS = dict(
    pvPower="pvEnergy",
    loadPower="loadEnergy",
    gridImportPower="gridImportEnergy",
    gridExportPower="gridExportEnergy",
    batteryChargePower="essChargeEnergy",
    batteryDischargePower="essDischargeEnergy",
)


def extend(document):
    stats = document["given"]["statistics"]
    raw = [
        s
        for s in stats
        if s.get("sourceResolution") == "custom"
        and "comparison" not in s
        and "priceEvidence" not in s
    ]
    # Deduplicate the same physical buckets present in week/day documents.
    points = {p["start"]: p for s in raw for p in s["intervalPoints"]}
    points = sorted(points.values(), key=lambda p: p["start"])
    period = {"start": points[0]["start"], "end": points[-1]["end"]}
    if not any(
        s["period"] == period and s.get("sourceResolution") == "custom" and "comparison" not in s
        for s in stats
    ):
        combined = copy.deepcopy(raw[0])
        combined.update(period=period, intervalPoints=points)
        for metric in combined["metrics"]:
            metric["value"] = round(sum(p["values"][metric["name"]] for p in points), 4)
        stats.append(combined)
        totals = copy.deepcopy(combined)
        totals.update(view="TOTALS")
        totals.pop("intervalPoints")
        totals.pop("sourceResolution")
        stats.append(totals)
    # Ratios for exact totals/comparison documents, never sums of bucket ratios.
    for s in stats:
        if "priceEvidence" in s or (s["view"] != "TOTALS" and "comparison" not in s):
            continue
        values = {m["name"]: m["value"] for m in s["metrics"]}
        if "pvEnergy" not in values:
            continue
        definitions = [
            ("selfConsumptionRate", "pvEnergy", "pvToGridEnergy"),
            ("selfSufficiencyRate", "loadEnergy", "gridImportEnergy"),
        ]
        for name, denominator, deduction in definitions:
            value = round(100 * (values[denominator] - values[deduction]) / values[denominator], 4)
            s["metrics"] = [m for m in s["metrics"] if m["name"] != name]
            s["metrics"].append(
                dict(name=name, value=value, unit="%", completeness=1, calculationType="AGGREGATED")
            )
            if "comparison" in s:
                c = s["comparison"]
                baseline = {m["name"]: m["baselineValue"] for m in c["metrics"]}
                before = round(
                    100 * (baseline[denominator] - baseline[deduction]) / baseline[denominator], 4
                )
                c["metrics"] = [m for m in c["metrics"] if m["name"] != name]
                c["metrics"].append(
                    dict(
                        name=name,
                        currentValue=value,
                        baselineValue=before,
                        absoluteDifference=round(value - before, 4),
                        relativeDifferencePercent=round((value - before) / before * 100, 4),
                        unit="%",
                    )
                )
    history = []
    for p in points:
        start, end = map(datetime.fromisoformat, (p["start"], p["end"]))
        hours = (end - start).total_seconds() / 3600
        while start < end:
            history.append(
                dict(
                    timestamp=start.isoformat(),
                    values={
                        signal: round(p["values"][metric] / hours, 8)
                        for signal, metric in SIGNALS.items()
                    },
                )
            )
            start += timedelta(hours=1)
    document["given"]["history"] = [
        dict(
            period=period,
            resolution="1h",
            points=history,
            units={signal: "kW" for signal in SIGNALS},
            quality=copy.deepcopy(raw[0]["quality"]),
        )
    ]
    # Flat historical tariff is consistent with every existing cost/revenue bucket.
    # Equal-price candidates are samples, not a claim of a unique cheapest hour.
    periods = {json.dumps(s["period"], sort_keys=True): s["period"] for s in stats}
    stats[:] = [s for s in stats if "priceEvidence" not in s]
    for bounds in periods.values():
        begin, end = map(datetime.fromisoformat, (bounds["start"], bounds["end"]))
        windows = []
        cursor = begin
        while cursor + timedelta(hours=2) <= end and len(windows) < 3:
            windows.append(
                dict(
                    start=cursor.isoformat(),
                    end=(cursor + timedelta(hours=2)).isoformat(),
                    importPrice=0.8,
                )
            )
            cursor += timedelta(hours=2)
        if windows:
            stats.append(
                dict(
                    period=bounds,
                    view="TOTALS",
                    metrics=[],
                    quality=copy.deepcopy(raw[0]["quality"]),
                    priceEvidence=dict(
                        purpose="LOW_PRICE_WINDOWS",
                        status="READY",
                        currency="CNY",
                        priceUnit="CNY/kWh",
                        knownThrough=period["end"],
                        windows=windows,
                    ),
                )
            )
    return document


if __name__ == "__main__":
    for name in ("skill-weekly-growth", "skill-weekly-combo", "skill-routine"):
        path = ROOT / "fixtures" / f"{name}.yaml"
        path.write_text(
            json.dumps(extend(json.loads(path.read_text())), ensure_ascii=False, indent=2) + "\n"
        )
