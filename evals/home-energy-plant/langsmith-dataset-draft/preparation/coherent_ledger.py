"""Synthetic fixture ledger repair, not product dispatch or diagnosis logic."""

from __future__ import annotations

import copy
from datetime import datetime


def normalize(raw: dict, profile: str) -> dict:
    """Rebuild dependent evidence while preserving the authored incident windows."""
    g = raw["given"]
    points = g["history"][0]["points"]
    cfg = g["properties"]["propertyGroups"]["CONFIGURATION"]
    battery = cfg["battery"]
    capacity, eta, soc = 10.0, 0.94, 30.0  # Explicit home-v1 synthetic model.
    lower, upper = battery["dischargeCutoffSocPercent"], battery["chargeCutoffSocPercent"]
    energy = {}
    previous = None
    snapshot = g["snapshots"][0]["snapshot"]
    for i, point in enumerate(points):
        t = datetime.fromisoformat(point["timestamp"])
        if previous is not None:
            assert (t - previous).total_seconds() == 60
        previous = t
        v = point["values"]
        pv, load = v["pvPower"], v["loadPower"]
        current = i == len(points) - 1
        if current:
            pv, load = snapshot["power"]["pvActivePowerKw"], snapshot["power"]["loadActivePowerKw"]
        incident = t.date().isoformat() == "2026-10-02"
        hold = incident and (13 <= t.hour < 15 or 19 <= t.hour < 22)
        charge_blocked = any(
            e.get("impactCode") == "ESS_CHARGE_BLOCKED"
            and datetime.fromisoformat(e["occurredAt"]) <= t
            and (not e.get("recoveredAt") or t < datetime.fromisoformat(e["recoveredAt"]))
            for e in g["events"]
        )
        charge = min(
            max(pv - load, 0),
            battery["maximumChargePowerKw"],
            max(upper - soc, 0) / 100 * capacity / eta * 60,
        )
        discharge = min(
            max(load - pv, 0),
            battery["maximumDischargePowerKw"],
            max(soc - lower, 0) / 100 * capacity * eta * 60,
        )
        if hold or charge_blocked:
            charge = 0.0
        if hold:
            discharge = 0.0
        if current and profile != "schedule":
            charge = discharge = 0.0  # Preserve the authored current NO_ACTION assessment.
        charge, discharge = round(charge, 9), round(discharge, 9)
        net = load + charge - pv - discharge
        imp, exp = max(net, 0), max(-net, 0)
        direction = "CHARGING" if charge > 1e-8 else "DISCHARGING" if discharge > 1e-8 else "IDLE"
        grid = "IMPORTING" if imp > 1e-8 else "EXPORTING" if exp > 1e-8 else "IDLE"
        v.update(
            pvPower=pv,
            loadPower=load,
            batterySoc=round(soc, 6),
            batteryChargePower=charge,
            batteryDischargePower=discharge,
            gridImportPower=imp,
            gridExportPower=exp,
            essDirection=direction,
            gridDirection=grid,
            essChargeReason="ESS_FAULT"
            if charge_blocked
            else "SCHEDULE_NOT_ACTIVE"
            if hold
            else "SOC_UPPER_LIMIT_REACHED"
            if soc >= upper - 1e-5
            else "NO_PV_SURPLUS",
            essDischargeReason="SCHEDULE_NOT_ACTIVE"
            if hold
            else "DISCHARGE_CUTOFF_REACHED"
            if soc <= lower + 1e-5
            else "LOAD_EXCEEDS_LOCAL_SUPPLY",
            gridImportReason="LOAD_EXCEEDS_LOCAL_SUPPLY",
            gridExportReason="PV_SURPLUS_AFTER_LOCAL_USE",
        )
        assert abs(pv + discharge + imp - load - charge - exp) < 1e-8
        pv_load = min(pv, load)
        ess_load = min(discharge, load - pv_load)
        pv_ess = min(charge, pv - pv_load)
        paths = [
            ("PV", "LOAD", pv_load),
            ("ESS", "LOAD", ess_load),
            ("GRID", "LOAD", load - pv_load - ess_load),
            ("PV", "ESS", pv_ess),
            ("GRID", "ESS", charge - pv_ess),
            ("PV", "GRID", pv - pv_load - pv_ess),
            ("ESS", "GRID", discharge - ess_load),
        ]
        values = {
            k: x / 60
            for k, x in zip(
                (
                    "pvEnergy",
                    "loadEnergy",
                    "gridImportEnergy",
                    "gridExportEnergy",
                    "essChargeEnergy",
                    "essDischargeEnergy",
                ),
                (pv, load, imp, exp, charge, discharge),
                strict=True,
            )
        }
        index = t.hour * 4 + t.minute // 15
        price = -0.03 if 44 <= index < 52 else 0.85 if 72 <= index < 84 else 0.35
        values.update(
            importCost=values["gridImportEnergy"] * price,
            exportRevenue=values["gridExportEnergy"] * 0.35,
        )
        values["netCost"] = values["importCost"] - values["exportRevenue"]
        values["savings"] = values["loadEnergy"] * price - values["netCost"]
        energy[point["timestamp"]] = {
            "values": values,
            "energyPaths": [
                {"from": a, "to": b, "value": x / 60, "unit": "kWh"} for a, b, x in paths
            ],
        }
        soc += (charge * eta - discharge / eta) / 60 / capacity * 100
        assert lower - 1e-5 <= soc <= upper + 1e-5

    def totals(start, end):
        rows = [x["values"] for t, x in energy.items() if start <= t < end]
        return {k: sum(x[k] for x in rows) for k in next(iter(energy.values()))["values"]}

    for doc in g["statistics"]:
        for row in doc.get("intervalPoints", []):
            if row["start"] in energy:
                row.update(copy.deepcopy(energy[row["start"]]))
        values = totals(doc["period"]["start"], doc["period"]["end"])
        for metric in doc.get("metrics", []):
            metric["value"] = values[metric["name"]]
        comparison = doc.get("comparison")
        if comparison:
            bp = comparison["baselinePeriod"]
            baseline = totals(bp["start"], bp["end"])
            for metric in comparison["metrics"]:
                a, b = values[metric["name"]], baseline[metric["name"]]
                metric.update(
                    currentValue=a,
                    baselineValue=b,
                    absoluteDifference=a - b,
                    relativeDifferencePercent=100 * (a - b) / b if b else None,
                )
        pe = doc.get("priceEvidence", {})
        if pe.get("purpose") == "COST_CHANGE":
            for window in pe.get("windows", []):
                val = totals(window["start"], window["end"])
                window.update(
                    gridImportEnergy=val["gridImportEnergy"], importCost=val["importCost"]
                )

    v = points[-1]["values"]
    snapshot["battery"]["socPercent"] = round(soc, 6)  # Anchor follows the last minute.
    snapshot["power"].update(
        pvActivePowerKw=v["pvPower"],
        loadActivePowerKw=v["loadPower"],
        gridActivePowerKw=v["gridImportPower"] + v["gridExportPower"],
        essActivePowerKw=v["batteryChargePower"] + v["batteryDischargePower"],
    )
    snapshot["directions"].update(grid=v["gridDirection"], ess=v["essDirection"])
    snapshot["energyFlow"]["paths"] = [
        {"from": x["from"], "to": x["to"], "powerKw": x["value"] * 60, "basis": "DERIVED"}
        for x in energy[points[-1]["timestamp"]]["energyPaths"]
        if x["value"] > 1e-8
    ]
    if profile != "warning":
        g["snapshots"][0]["componentStates"]["ess"] = v["essDirection"]
    props = g["properties"]["propertyGroups"]
    strategy = props["STRATEGY_AND_PLAN"]
    strategy["objective"] = cfg["strategy"]
    a = g["properties"]["currentBehaviorAssessment"]
    a["energyContext"].update(
        householdDeficitKw=max(v["loadPower"] - v["pvPower"], 0),
        pvSurplusKw=max(v["pvPower"] - v["loadPower"], 0),
        eligibleLocalSupplyKw=v["pvPower"] + v["batteryDischargePower"],
        eligibleEssChargePowerKw=max(v["pvPower"] - v["loadPower"], 0),
    )
    if profile == "schedule":
        assert v["essDirection"] == "DISCHARGING"
        strategy.update(
            activeSchedule={
                "start": "2026-10-03T18:00:00+08:00",
                "end": "2026-10-03T21:00:00+08:00",
                "action": "DISCHARGE_TO_LOAD",
                "targetSocPercent": None,
            },
            effectiveDispatch="DISCHARGE_TO_LOAD",
        )
        a.update(
            effectiveAction="DISCHARGE_TO_LOAD",
            expectedEssDirection="DISCHARGING",
            scheduleActive=True,
            bindingReasons=[
                {
                    "code": "SCHEDULE_ACTIVE",
                    "subject": "ESS",
                    "category": "CONFIGURATION",
                    "userMessage": "The configured discharge period is active.",
                }
            ],
            decisiveConditions=["SCHEDULE_ACTIVE"],
        )
    if profile == "warning":
        props["ESS_OPERATION"].update(chargeAllowed=False, chargeRestriction="ESS_FAULT")
        a["permissions"]["charge"] = "BLOCKED"
        a["bindingReasons"] = [
            {
                "code": "ESS_FAULT",
                "subject": "ESS",
                "category": "FAULT",
                "userMessage": "The active battery warning blocks charging.",
            }
        ]
        a["decisiveConditions"] = ["ESS_FAULT"]
    return {
        "capacity_kwh": capacity,
        "efficiency": eta,
        "initial_soc_percent": 30,
        "minute_points": len(points),
        "anchor_soc_percent": snapshot["battery"]["socPercent"],
        "preserved_incidents": ["D04_export_13_15", "D02_idle_19_22", "D07_load_step"],
        "profile": profile,
    }
