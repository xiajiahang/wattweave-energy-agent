import copy
import gzip
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

root = Path.cwd()
p = root / "evals/home-energy-plant/langsmith-dataset-draft"
out = p / "preparation/advice-v5"
out.mkdir(exist_ok=True)
source = p / "preparation/coherent-v4/profiles/general"
raw = json.loads(gzip.decompress((source / "scenario.json.gz").read_bytes()))
raw["id"] = "eval-advice-v5"
raw["given"]["context"]["plantId"] = "plant-eval-advice-v5"
g = raw["given"]
count = 0
for doc in g["statistics"]:
    for row in doc.get("intervalPoints", []):
        row["values"]["pvToGridEnergy"] = sum(
            x["value"]
            for x in row.get("energyPaths", [])
            if x["from"] == "PV" and x["to"] == "GRID"
        )
    if doc.get("intervalPoints"):
        value = sum(row["values"]["pvToGridEnergy"] for row in doc["intervalPoints"])
        template = copy.deepcopy(doc["metrics"][0])
        template.update(name="pvToGridEnergy", value=value, unit="kWh")
        doc["metrics"].append(template)
        count += 1
# Retain the authored ledger and all earlier evidence; add tariff-only exact windows.
quality = copy.deepcopy(g["statistics"][0]["quality"])
for a, b in [("2026-09-21", "2026-09-28"), ("2026-09-27", "2026-10-04")]:
    start = a + "T00:00:00+08:00"
    end = b + "T00:00:00+08:00"
    cursor = datetime.fromisoformat(start)
    stop = datetime.fromisoformat(end)
    windows = []
    intervals = []
    while cursor < stop:
        date = cursor.date().isoformat()
        windows.append(
            {
                "start": date + "T11:00:00+08:00",
                "end": date + "T13:00:00+08:00",
                "importPrice": -0.03,
            }
        )
        for i in range(96):
            t = cursor + timedelta(minutes=15 * i)
            price = -0.03 if 44 <= i < 52 else 0.85 if 72 <= i < 84 else 0.35
            intervals.append(
                {
                    "start": t.isoformat(),
                    "end": (t + timedelta(minutes=15)).isoformat(),
                    "importPrice": price,
                }
            )
        cursor += timedelta(days=1)
    g["statistics"].append(
        {
            "period": {"start": start, "end": end},
            "view": "TOTALS",
            "metrics": [],
            "quality": quality,
            "priceEvidence": {
                "purpose": "LOW_PRICE_WINDOWS",
                "status": "READY",
                "currency": "CNY",
                "priceUnit": "CNY/kWh",
                "knownThrough": end,
                "windows": windows[:3],
            },
        }
    )
print("ENRICHED", count, flush=True)
sys.path.insert(0, "/path/to/wattweave-plant-data-generator/src")
from sqlalchemy import create_engine  # noqa: E402 -- explicit sibling imports
from wattweave_plant_data.compiler import compile_scenario  # noqa: E402 -- explicit sibling imports
from wattweave_plant_data.contracts import ContractCatalog  # noqa: E402 -- explicit sibling imports
from wattweave_plant_data.models import ScenarioDefinition  # noqa: E402 -- explicit sibling imports
from wattweave_plant_data.storage import (  # noqa: E402 -- explicit sibling imports
    Base,
    SqlAlchemyFixtureRepository,
)

pg = Path("/path/to/wattweave-plant-data-generator")
scenario = ScenarioDefinition.model_validate(raw)
catalog = ContractCatalog.load(pg / "contracts/home-energy-plant")
bundle = compile_scenario(scenario, catalog=catalog, templates_directory=pg / "scenarios/templates")
print("COMPILED", flush=True)
db = Path("/tmp/wattweave-advice-v5c-20261015.sqlite3")  # noqa: S108 -- isolated synthetic fixture
assert not db.exists()
engine = create_engine("sqlite:///" + str(db))
Base.metadata.create_all(engine)
repo = SqlAlchemyFixtureRepository(engine)
repo.register_plant("plant-eval-advice-v5", "TEST")
repo.apply(bundle, scenario, catalog)
engine.dispose()
payload = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()
gzip.open(out / "scenario.json.gz", "wb").write(payload)
env = json.loads((source / "environment.json").read_text())
env.update(
    fixture_recipe_version=5,
    database_path=str(db),
    plant_id="plant-eval-advice-v5",
    scenario_path=str(out / "scenario.json.gz"),
    scenario_sha256=hashlib.sha256(payload).hexdigest(),
    statistics_sha256=hashlib.sha256(
        json.dumps(g["statistics"], sort_keys=True).encode()
    ).hexdigest(),
)
(out / "environment.json").write_text(json.dumps(env, indent=2) + "\n")
print("READY", flush=True)
