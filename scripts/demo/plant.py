"""Synthetic home. One minute samples, lossless 10 kWh battery, local time."""

from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
PROFILE = dict(
    name="WattWeave · 示例家庭",
    timezone=ZONE.key,
    currency="CNY",
    systemSpecs=dict(pvCapacityKw=5, essPowerKw=3, batteryCapacityKwh=10),
)
CONFIG = dict(
    strategy="SELF_CONSUMPTION",
    battery=dict(
        chargeCutoffSocPercent=80,
        dischargeCutoffSocPercent=20,
        backupReserveSocPercent=20,
        maximumChargePowerKw=3,
        maximumDischargePowerKw=3,
        dailySchedule=dict(timezone=ZONE.key, periods=[]),
    ),
)


class UnsupportedError(ValueError):
    """Valid contract option outside the local sample."""


def local(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(ZONE)


def window(args, now, days=31):
    start, end = local(args["start"]), local(args["end"])
    if not timedelta() < end - start <= days * DAY:
        raise ValueError("Invalid interval")
    if end > now:
        raise ValueError("End is in the future. Use the current Plant time or earlier.")
    return start, end


def period(start, end):
    return dict(start=start.isoformat(), end=end.isoformat(), timezone=ZONE.key, endExclusive=True)


def sample(t):
    hour = t.hour + t.minute / 60
    # From 08:00 to 12:00 the surplus adds 6 kWh. Discharge ends at 22:00.
    load = 1.5 if 8 <= hour < 12 else 1
    pv = 3 if 8 <= hour < 12 else (2 + t.weekday() / 4 if 12 <= hour < 16 else 0)
    battery = -1.5 if 8 <= hour < 12 else (1 if 16 <= hour < 22 else 0)
    soc = 20 + 15 * min(4, max(0, hour - 8)) - 10 * min(6, max(0, hour - 16))
    return dict(
        pvPower=pv,
        loadPower=load,
        batteryPower=battery,
        gridPower=load - pv - battery,
        batterySoc=round(soc, 3),
    )


def snapshot(now):
    row = sample(now)
    grid, ess = row["gridPower"], row["batteryPower"]

    def component(power, **extra):
        return dict(
            updatedAt=now.isoformat(),
            dataStatus="FRESH",
            properties=dict(activePowerKw=abs(power), **extra),
        )

    components = dict(
        pv=component(row["pvPower"]),
        load=component(row["loadPower"]),
        ess=component(
            ess,
            direction="CHARGING" if ess < 0 else "DISCHARGING" if ess else "IDLE",
            socPercent=row["batterySoc"],
        ),
        grid=component(
            grid, direction="IMPORTING" if grid > 0 else "EXPORTING" if grid else "IDLE"
        ),
    )
    paths = [
        {"from": a, "to": b, "powerKw": p}
        for a, b, p in [
            ("PV", "LOAD", min(row["pvPower"], row["loadPower"])),
            ("PV", "ESS", -ess),
            ("ESS", "LOAD", ess),
            ("GRID", "LOAD", grid),
            ("PV", "GRID", -grid),
        ]
        if p > 0
    ]
    return dict(
        components=components,
        energyFlow=dict(status="AVAILABLE", updatedAt=now.isoformat(), paths=paths),
    )


def series(args, now):
    start, end = window(args, now, 7)
    t = start.replace(second=0, microsecond=0)
    if t < start:
        t += MINUTE
    rows = []
    while t < end:
        row = sample(t)
        rows.append(dict(time=t.isoformat(), **{k: row[k] for k in args["signals"]}))
        t += MINUTE
    n = len(rows)
    if not n:
        raise ValueError("No minute in interval")
    coverage = dict(
        expectedSourcePoints=n,
        availableSourcePoints=n,
        missingPeriodCount=0,
        missingPeriodsComplete=True,
        missingPeriods=[],
    )
    summary = {}
    for key in args["signals"]:

        def point(row, signal=key):
            return dict(time=row["time"], value=row[signal])

        low, high = (point(f(rows, key=lambda r, k=key: r[k])) for f in (min, max))
        if key == "batterySoc":
            summary[key] = dict(
                unit="%",
                coverage=coverage,
                minimum=low,
                maximum=high,
                first=point(rows[0]),
                last=point(rows[-1]),
                changePercentagePoints=round(rows[-1][key] - rows[0][key], 3),
            )
        else:
            summary[key] = dict(
                unit="kW",
                coverage=coverage,
                min=low,
                max=high,
                average=round(sum(r[key] for r in rows) / n, 5),
            )
    result = dict(
        period=period(start, end), summary=summary, responseMode=args.get("responseMode", "DETAIL")
    )
    if result["responseMode"] == "DETAIL":
        points = rows if n <= 96 else [rows[round(i * (n - 1) / 95)] for i in range(96)]
        result.update(
            points=points,
            sampling=dict(
                mode="ADAPTIVE",
                sourceInterval="PT1M",
                returnedPointCount=len(points),
                summaryBasis="FULL_SOURCE_SERIES",
            ),
        )
    return result


def events(args, now):
    start, end = window(args, now)
    if "cursor" in args:
        raise ValueError("No active cursor")
    t = start.replace(hour=22, minute=0, second=0, microsecond=0)
    records = []
    while t < end:
        if t >= start and t.weekday() in (0, 2, 4):
            record = dict(
                subject="ESS",
                type="RESERVE_REACHED",
                level="INFO",
                status="OCCURRED",
                occurredAt=t.isoformat(),
                recoveredAt=None,
                lifecycleKind="POINT",
                message="示例电池已到达 20% 放电下限",
            )
            if all(
                record[k] in args.get(k + "s" if k != "status" else "statuses", [record[k]])
                for k in ("subject", "level", "status")
            ):
                records.append(record)
        t += DAY
    result = dict(
        period=period(start, end),
        asOf=now.isoformat(),
        totalEvents=len(records),
        responseMode=args.get("responseMode", "DETAIL"),
    )
    if result["responseMode"] == "SUMMARY":
        result["summary"] = dict(
            groups=[dict(subject="ESS", level="INFO", status="OCCURRED", count=len(records))]
            if records
            else []
        )
    else:
        result.update(events=records[::-1], nextCursor=None)
    return result


def segments(start, end):
    while start < end:
        stop = min(end, start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        yield start, stop, sample(start)
        start = stop


def totals(start, end, names):
    energy = Counter()
    for a, b, row in segments(start, end):
        hours = (b - a).total_seconds() / 3600
        grid, battery = row["gridPower"], row["batteryPower"]
        for key, value in dict(
            pvEnergy=row["pvPower"],
            loadEnergy=row["loadPower"],
            gridImportEnergy=max(grid, 0),
            gridExportEnergy=max(-grid, 0),
            pvToGridEnergy=max(-grid, 0),
            essChargeEnergy=max(-battery, 0),
            essDischargeEnergy=max(battery, 0),
        ).items():
            energy[key] += hours * value
    cost = energy["gridImportEnergy"] * 0.6
    revenue = energy["gridExportEnergy"] * 0.3
    energy.update(importCost=cost, exportRevenue=revenue, netCost=cost - revenue)
    if not set(names) <= energy.keys():
        raise UnsupportedError("Use energy totals, importCost, exportRevenue or netCost.")
    return [
        dict(name=k, value=round(energy[k], 5), unit="kWh" if k.endswith("Energy") else "CNY")
        for k in names
    ]


def composition(start, end, metric):
    names = [
        "loadEnergy",
        "pvEnergy",
        "essChargeEnergy",
        "essDischargeEnergy",
        "gridImportEnergy",
        "gridExportEnergy",
    ]
    data = {r["name"]: r["value"] for r in totals(start, end, names)}
    direct = max(
        0, round(data["loadEnergy"] - data["essDischargeEnergy"] - data["gridImportEnergy"], 5)
    )
    paths = {
        "loadEnergy": [
            ("PV", "LOAD", direct),
            ("ESS", "LOAD", data["essDischargeEnergy"]),
            ("GRID", "LOAD", data["gridImportEnergy"]),
        ],
        "pvEnergy": [
            ("PV", "LOAD", direct),
            ("PV", "ESS", data["essChargeEnergy"]),
            ("PV", "GRID", data["gridExportEnergy"]),
        ],
        "essChargeEnergy": [("PV", "ESS", data["essChargeEnergy"]), ("GRID", "ESS", 0)],
    }
    total = data[metric]
    components = [
        {
            "from": a,
            "to": b,
            "value": value,
            "sharePercent": round(100 * value / total, 3) if total else None,
        }
        for a, b, value in paths[metric]
    ]
    return dict(metric=metric, unit="kWh", totalValue=total, components=components, status="READY")


def statistics(args, now):
    if "priceAnalysis" in args:
        raise UnsupportedError("Demo supports totals, comparison and chronological breakdown.")
    start, end = window(args, now, 366)
    names = args["metrics"]
    result = dict(period=period(start, end), metrics=totals(start, end, names))
    if spec := args.get("comparison"):
        a, b = (
            (start - (end - start), start)
            if spec["mode"] == "PREVIOUS_EQUIVALENT_PERIOD"
            else window(spec, now, 366)
        )
        metrics = []
        for current, base in zip(result["metrics"], totals(a, b, names), strict=True):
            diff = round(current["value"] - base["value"], 5)
            v = base["value"]
            metrics.append(
                dict(
                    name=base["name"],
                    baselineValue=v,
                    difference=diff,
                    changePercent=round(100 * diff / v, 3) if v else None,
                    status="READY",
                )
            )
        result["comparison"] = dict(baselinePeriod=period(a, b), metrics=metrics)
    if spec := args.get("breakdown"):
        if spec["groupBy"] == "TIME_OF_DAY" or "comparison" in args:
            raise UnsupportedError("Query trend and comparison separately. Use DAY or TIME.")
        items = []
        a = start
        while a < end:
            if len(items) >= 192:
                raise ValueError("Use fewer than 193 buckets.")
            gran = spec.get("granularity", "DAY")
            floor = a.replace(second=0, microsecond=0)
            if gran == "DAY":
                b = floor.replace(hour=0, minute=0) + DAY
            elif gran == "HOUR":
                b = floor.replace(minute=0) + timedelta(hours=1)
            else:
                step = spec["bucketMinutes"]
                b = floor + MINUTE * (step - floor.minute % step)
            b = min(b, end)
            metric = totals(a, b, [spec["metric"]])[0]
            items.append(
                dict(date=a.date().isoformat(), value=metric["value"])
                if spec["groupBy"] == "DAY"
                else dict(
                    start=a.isoformat(),
                    end=b.isoformat(),
                    value=metric["value"],
                    unit=metric["unit"],
                )
            )
            a = b
        if spec["focus"] == "EXTREMES":
            ordered = sorted(items, key=lambda x: x["value"])
            result["breakdown"] = dict(
                **spec,
                lowest=ordered[:3],
                highest=ordered[::-1][:3],
                tiesOmitted=len(ordered) > 3
                and (
                    ordered[2]["value"] == ordered[3]["value"]
                    or ordered[-3]["value"] == ordered[-4]["value"]
                ),
            )
        else:
            if spec["focus"] == "DISTRIBUTION":
                total = sum(i["value"] for i in items)
                for i in items:
                    i["sharePercent"] = round(100 * i["value"] / total, 3) if total else None
            result["breakdown"] = dict(**spec, items=items)
    if request := args.get("composition"):
        metric = request["metric"]
        if request["scope"] == "PERIOD":
            result["composition"] = dict(scope="PERIOD", **composition(start, end, metric))
        else:
            breakdown = result.get("breakdown", {})
            if breakdown.get("groupBy") != "TIME":
                raise UnsupportedError("Use TIME breakdown for bucket composition.")
            buckets = [
                dict(
                    start=i["start"],
                    end=i["end"],
                    **composition(local(i["start"]), local(i["end"]), metric),
                )
                for i in breakdown["items"]
            ]
            result["composition"] = dict(
                scope="TIME_BUCKETS",
                metric=metric,
                unit="kWh",
                granularity=breakdown["granularity"],
                buckets=buckets,
            )
            if "bucketMinutes" in breakdown:
                result["composition"]["bucketMinutes"] = breakdown["bucketMinutes"]
    return result


def classify(kind, row):
    if kind == "ESS_NOT_CHARGING" and row["batteryPower"] >= 0:
        if row["gridPower"] < 0:
            return "SOC_UPPER_LIMIT_REACHED", "SOC_UPPER_LIMIT_BINDING"
        return "NO_SURPLUS_ENERGY", "NO_SURPLUS_ENERGY_ESTABLISHED"
    if kind == "ESS_NOT_DISCHARGING" and row["batteryPower"] <= 0:
        if row["gridPower"] > 0:
            return "DISCHARGE_CUTOFF_REACHED", "DISCHARGE_CUTOFF_BINDING"
        return "NO_LOAD_DEFICIT", "NO_LOAD_DEFICIT_ESTABLISHED"
    if kind == "UNEXPECTED_GRID_IMPORT" and row["gridPower"] > 0:
        return "LOAD_EXCEEDS_LOCAL_SUPPLY", "LOAD_DEFICIT_ESTABLISHED"
    if kind == "UNEXPECTED_GRID_EXPORT" and row["gridPower"] < 0:
        return "PV_SURPLUS_AFTER_LOCAL_USE", "PV_SURPLUS_ESTABLISHED"
    if kind == "LOW_PV_GENERATION":
        if not row["pvPower"]:
            return "EXPECTED_TIME_OF_DAY", "TIME_OF_DAY_EXPECTATION"
        return "NO_VALID_BASELINE", "DATA_QUALITY_LIMITATION"
    return "PREMISE_NOT_OBSERVED", "PREMISE_NOT_OBSERVED"


def diagnosis(args, now):
    kind = args["diagnosticType"]
    target = args["time"]["target"]
    if "baseline" in args["time"]:
        raise UnsupportedError("Demo has no independent weather or irradiance baseline.")
    interval = target["kind"] == "INTERVAL"
    if interval:
        start, end = window(target, now, 7)
        periods = list(segments(start, end))
    else:
        t = local(target["observedAt"])
        if t > now:
            raise ValueError("Future observation")
        periods = [(t, t, sample(t))]
    findings = {}
    spans = []
    for a, b, row in periods:
        code, finding = classify(kind, row)
        unknown = code == "NO_VALID_BASELINE"
        outcome = dict(
            code=code,
            certainty="UNKNOWN" if unknown else "CONFIRMED",
            normality="UNKNOWN" if unknown else "NORMAL",
            recommendedActionCode="REQUEST_VALID_BASELINE" if unknown else "MONITOR_OPERATION",
        )
        findings.setdefault(finding, dict(code=finding, values={"time": a.isoformat(), **row}))
        if spans and spans[-1]["outcome"] == outcome:
            spans[-1]["end"] = b.isoformat()
        else:
            spans.append(
                dict(
                    start=a.isoformat(),
                    end=b.isoformat(),
                    observedBehavior=finding,
                    outcome=outcome,
                )
            )
    codes = {s["outcome"]["code"] for s in spans}
    result = dict(
        diagnosticType=kind,
        time=args["time"],
        findings=list(findings.values()),
        missing=["VALID_BASELINE"] if "NO_VALID_BASELINE" in codes else [],
        outcome=spans[0]["outcome"] if len(codes) == 1 else None,
    )
    if interval:
        premise = "THROUGHOUT"
        if "NO_VALID_BASELINE" in codes:
            premise = "UNKNOWN"
        elif "PREMISE_NOT_OBSERVED" in codes:
            premise = "NOT_OBSERVED" if len(codes) == 1 else "PARTIAL"
        result["intervalAssessment"] = dict(
            premise=premise,
            coverage="COMPLEX" if len(spans) > 5 else "COMPLETE",
            keyPeriods=spans[:5],
        )
    return result


HANDLERS = {
    "get_plant_context": lambda args, now: PROFILE,
    "get_plant_configuration": lambda args, now: CONFIG,
    "get_plant_snapshot": lambda args, now: snapshot(now),
    "get_plant_timeseries": series,
    "get_plant_events": events,
    "get_plant_statistics": statistics,
    "diagnose_plant_behavior": diagnosis,
}
