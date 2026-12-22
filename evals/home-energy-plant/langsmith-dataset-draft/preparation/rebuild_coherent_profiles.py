"""Rebuild isolated v4 fixtures from preserved profiles; no platform writes."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

from coherent_ledger import normalize


def main():
    a = argparse.ArgumentParser()
    a.add_argument(
        "--profile",
        required=True,
        choices=["general", "no_charge", "grid_import", "schedule", "warning", "injection"],
    )
    a.add_argument("--generator", type=Path, required=True)
    a.add_argument("--package", type=Path, required=True)
    a.add_argument("--output", type=Path, required=True)
    a.add_argument("--database", type=Path, required=True)
    n = a.parse_args()
    assert not n.database.exists(), "Use a fresh isolated database"
    assert n.database.resolve() != (n.generator / "plant-data.sqlite3").resolve()
    sys.path.insert(0, str(n.generator / "src"))
    from sqlalchemy import create_engine
    from wattweave_plant_data.compiler import compile_scenario
    from wattweave_plant_data.contracts import ContractCatalog
    from wattweave_plant_data.models import ScenarioDefinition
    from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

    source = n.package / "preparation/profiles" / n.profile / "scenario.json.gz"
    raw = json.loads(gzip.decompress(source.read_bytes()))
    raw["id"] = "eval-coherent-v4-" + n.profile
    raw["given"]["context"]["plantId"] = "plant-eval-v4-" + n.profile
    print("NORMALIZING", n.profile, flush=True)
    report = normalize(raw, n.profile)
    print("LEDGER_READY", n.profile, flush=True)
    scenario = ScenarioDefinition.model_validate(raw)
    catalog = ContractCatalog.load(n.generator / "contracts/home-energy-plant")
    bundle = compile_scenario(
        scenario, catalog=catalog, templates_directory=n.generator / "scenarios/templates"
    )
    print("COMPILED", n.profile, flush=True)
    engine = create_engine("sqlite:///" + str(n.database))
    Base.metadata.create_all(engine)
    repo = SqlAlchemyFixtureRepository(engine)
    repo.register_plant(raw["given"]["context"]["plantId"], "TEST")
    repo.apply(bundle, scenario, catalog)
    engine.dispose()
    out = n.output / "profiles" / n.profile
    out.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()
    with gzip.GzipFile(filename=str(out / "scenario.json.gz"), mode="wb", mtime=0) as f:
        f.write(payload)
    old = json.loads(
        (n.package / "preparation/profiles" / n.profile / "environment.json").read_text()
    )
    env = {
        **old,
        "fixture_recipe_version": 4,
        "database_path": str(n.database.resolve()),
        "plant_id": raw["given"]["context"]["plantId"],
        "scenario_path": str((out / "scenario.json.gz").resolve()),
        "scenario_sha256": hashlib.sha256(payload).hexdigest(),
    }
    env["history_sha256"] = hashlib.sha256(
        json.dumps(raw["given"]["history"], sort_keys=True).encode()
    ).hexdigest()
    env["statistics_sha256"] = hashlib.sha256(
        json.dumps(raw["given"]["statistics"], sort_keys=True).encode()
    ).hexdigest()
    for name, value in [
        ("environment.json", env),
        (
            "consistency.json",
            {**report, "source_preserved": str(source), "platform_modified": False},
        ),
    ]:
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    print("PREPARED", n.profile, str(out), flush=True)


if __name__ == "__main__":
    main()
