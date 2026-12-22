"""Restore an exact archived TEST scenario; do not regenerate its observations."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def restore(generator_root: Path, profile: str, database: Path):
    if database.resolve() == (generator_root / "plant-data.sqlite3").resolve():
        raise ValueError("Use an isolated TEST database")
    sys.path.insert(0, str(generator_root / "src"))
    from sqlalchemy import create_engine
    from wattweave_plant_data.compiler import compile_scenario
    from wattweave_plant_data.contracts import ContractCatalog
    from wattweave_plant_data.models import ScenarioDefinition
    from wattweave_plant_data.storage import Base, SqlAlchemyFixtureRepository

    env = json.loads((ROOT / "profiles" / profile / "environment.json").read_text())
    archive = ROOT / "profiles" / profile / "scenario.json.gz"
    payload = gzip.decompress(archive.read_bytes())
    assert hashlib.sha256(payload).hexdigest() == env["scenario_sha256"]
    provenance = json.loads((ROOT / "provenance.json").read_text())
    template = generator_root / "scenarios/templates/standard-home.yaml"
    expected = next(
        a["sha256"]
        for a in provenance["source_assets"]
        if a["path"].endswith("/scenarios/templates/standard-home.yaml")
    )
    assert hashlib.sha256(template.read_bytes()).hexdigest() == expected
    contract = generator_root / "contracts/home-energy-plant/assets/tool-schemas.json"
    assert hashlib.sha256(contract.read_bytes()).hexdigest() == provenance["tool_contract_sha256"]
    scenario = ScenarioDefinition.model_validate(json.loads(payload))
    catalog = ContractCatalog.load(generator_root / "contracts/home-energy-plant")
    bundle = compile_scenario(
        scenario, catalog=catalog, templates_directory=generator_root / "scenarios/templates"
    )
    assert bundle.documents["context"]["plantId"] == env["plant_id"]
    database.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine("sqlite:///" + str(database))
    try:
        Base.metadata.create_all(engine)
        repo = SqlAlchemyFixtureRepository(engine)
        repo.register_plant(env["plant_id"], "TEST")
        repo.apply(bundle, scenario, catalog)
    finally:
        engine.dispose()
    print(
        json.dumps(
            {
                "profile": profile,
                "database": str(database),
                "plant_id": env["plant_id"],
                "clock": env["clock"],
                "archived_scenario_verified": True,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generator-root", type=Path, required=True)
    parser.add_argument(
        "--profile",
        choices=["general", "no_charge", "grid_import", "schedule", "warning", "injection"],
        required=True,
    )
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    restore(args.generator_root.resolve(), args.profile, args.database.resolve())
