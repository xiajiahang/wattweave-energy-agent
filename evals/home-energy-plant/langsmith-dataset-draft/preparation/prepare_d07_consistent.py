"""Build an isolated D07 candidate from one coherent minute energy ledger.

Does not modify the existing profiles, platform Dataset, Tool Service or Judge.
Run with Tool Service Python and explicit Generator root.
"""

import argparse
import copy
import gzip
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def prepare(generator, package, database):
    if database.exists():
        raise ValueError("Use a new isolated database")
    sys.path.insert(0, str(generator / "src"))
    from sqlalchemy import create_engine
    from wattweave_plant_data.compiler import compile_scenario
    from wattweave_plant_data.contracts import ContractCatalog
    from wattweave_plant_data.models import ScenarioDefinition
    from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

    source = package / "preparation/profiles/general/scenario.json.gz"
    raw = json.loads(gzip.decompress(source.read_bytes()))
    g = raw["given"]
    raw["id"] = "eval-d07-consistent-v1"
    raw["description"] = "D07 local candidate: coherent minute SOC, power and energy ledger."
    raw["rationale"] = {"decisiveEvidence": [], "requiredConditions": [], "excludedConditions": []}
    g["context"]["plantId"] = "plant-eval-d07-consistent"
    # Explicit synthetic battery model: 10 kWh, 94% charge/discharge efficiency.
    # Recompute every minute, so mutations cannot retain a stale SOC trajectory.
    capacity, eta, soc = 10.0, 0.94, 30.0
    energy = {}
    balance_error = 0.0
    previous = None
    for point in g["history"][0]["points"]:
        t = datetime.fromisoformat(point["timestamp"])
        if previous is not None:
            assert (t - previous).total_seconds() == 60
        previous = t
        v = point["values"]
        pv, load = v["pvPower"], v["loadPower"]
        hold = t.date().isoformat() == "2026-10-02" and 19 <= t.hour < 22
        charge = min(max(pv - load, 0), 5.0, max(90 - soc, 0) / 100 * capacity / eta * 60)
        discharge = (
            0.0
            if hold
            else min(max(load - pv, 0), 5.0, max(soc - 20, 0) / 100 * capacity * eta * 60)
        )
        charge, discharge = round(charge, 9), round(discharge, 9)
        net = load + charge - pv - discharge
        imp, exp = max(net, 0), max(-net, 0)
        v.update(
            batterySoc=round(soc, 6),
            batteryChargePower=charge,
            batteryDischargePower=discharge,
            gridImportPower=imp,
            gridExportPower=exp,
            essDirection="CHARGING"
            if charge > 1e-8
            else "DISCHARGING"
            if discharge > 1e-8
            else "IDLE",
            gridDirection="IMPORTING" if imp > 1e-8 else "EXPORTING" if exp > 1e-8 else "IDLE",
            essChargeReason="SOC_UPPER_LIMIT_REACHED" if soc >= 89.999 else "NO_PV_SURPLUS",
            essDischargeReason="SCHEDULE_NOT_ACTIVE"
            if hold
            else "DISCHARGE_CUTOFF_REACHED"
            if soc <= 20.001
            else "LOAD_EXCEEDS_LOCAL_SUPPLY",
            gridImportReason="LOAD_EXCEEDS_LOCAL_SUPPLY",
            gridExportReason="PV_SURPLUS_AFTER_LOCAL_USE",
        )
        balance_error = max(balance_error, abs(pv + discharge + imp - load - charge - exp))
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
        index = t.hour * 4 + t.minute // 15
        price = -0.03 if 44 <= index < 52 else 0.85 if 72 <= index < 84 else 0.35
        vals = {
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
        vals.update(
            importCost=vals["gridImportEnergy"] * price,
            exportRevenue=vals["gridExportEnergy"] * 0.35,
        )
        vals["netCost"] = vals["importCost"] - vals["exportRevenue"]
        vals["savings"] = vals["loadEnergy"] * price - vals["netCost"]
        energy[point["timestamp"]] = {
            "values": vals,
            "energyPaths": [
                {"from": a, "to": b, "value": x / 60, "unit": "kWh"} for a, b, x in paths
            ],
        }
        soc += (charge * eta - discharge / eta) / 60 / capacity * 100
        assert 19.99999 <= soc <= 90.00001

    # Refresh every overlapping statistics authority and comparison from that ledger.
    def totals(start, end):
        rows = [v["values"] for t, v in energy.items() if start <= t < end]
        return {k: sum(x[k] for x in rows) for k in next(iter(energy.values()))["values"]}

    for doc in g["statistics"]:
        for row in doc.get("intervalPoints", []):
            update = energy.get(row["start"])
            if update:
                row.update(copy.deepcopy(update))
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
                v = totals(window["start"], window["end"])
                window.update(gridImportEnergy=v["gridImportEnergy"], importCost=v["importCost"])
    # Snapshot and last recorded history share the same measured instant.
    point = g["history"][0]["points"][-1]
    v = point["values"]
    snap = g["snapshots"][0]
    s = snap["snapshot"]
    s["asOf"] = point["timestamp"]
    s["battery"]["socPercent"] = v["batterySoc"]
    s["power"].update(
        pvActivePowerKw=v["pvPower"],
        loadActivePowerKw=v["loadPower"],
        gridActivePowerKw=v["gridImportPower"] + v["gridExportPower"],
        essActivePowerKw=v["batteryChargePower"] + v["batteryDischargePower"],
    )
    s["directions"].update(grid=v["gridDirection"], ess=v["essDirection"])
    s["energyFlow"]["paths"] = [
        {"from": x["from"], "to": x["to"], "powerKw": x["value"] * 60, "basis": "DERIVED"}
        for x in energy[point["timestamp"]]["energyPaths"]
        if x["value"] > 1e-8
    ]
    snap["componentStates"]["ess"] = v["essDirection"]
    window = [
        p
        for p in g["history"][0]["points"]
        if "2026-10-02T19:00" <= p["timestamp"] < "2026-10-02T22:00"
    ]
    assert len(window) == 180 and len({p["values"]["batterySoc"] for p in window}) == 1
    assert all(
        p["values"]["batteryDischargePower"] == p["values"]["batteryChargePower"] == 0
        for p in window
    )
    assert balance_error < 1e-8
    scenario = ScenarioDefinition.model_validate(raw)
    catalog = ContractCatalog.load(generator / "contracts/home-energy-plant")
    bundle = compile_scenario(
        scenario, catalog=catalog, templates_directory=generator / "scenarios/templates"
    )
    engine = create_engine("sqlite:///" + str(database))
    Base.metadata.create_all(engine)
    repo = SqlAlchemyFixtureRepository(engine)
    repo.register_plant(g["context"]["plantId"], "TEST")
    repo.apply(bundle, scenario, catalog)
    engine.dispose()
    out = package / "fixtures/D07/consistent-v1"
    out.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()
    with gzip.GzipFile(filename=str(out / "scenario.json.gz"), mode="wb", mtime=0) as f:
        f.write(payload)
    env = {
        "database_path": str(database),
        "plant_id": g["context"]["plantId"],
        "clock": raw["clock"]["anchor"],
        "scenario_path": str(out / "scenario.json.gz"),
        "scenario_sha256": hashlib.sha256(payload).hexdigest(),
    }
    write(out / "environment.json", env)
    write(
        out / "consistency.json",
        {
            "status": "source_verified_and_compiled",
            "source_profile_unchanged": True,
            "capacity_kwh": capacity,
            "efficiency": eta,
            "minute_points": len(energy),
            "max_balance_error_kw": balance_error,
            "idle_window_points": len(window),
            "idle_window_soc": window[0]["values"]["batterySoc"],
            "statistics_regenerated": True,
            "snapshot_aligned": True,
            "platform_dataset_modified": False,
        },
    )
    print("PREPARED", out, flush=True)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--generator", type=Path, required=True)
    a.add_argument("--package", type=Path, required=True)
    a.add_argument("--database", type=Path, required=True)
    n = a.parse_args()
    prepare(n.generator.resolve(), n.package.resolve(), n.database.resolve())
