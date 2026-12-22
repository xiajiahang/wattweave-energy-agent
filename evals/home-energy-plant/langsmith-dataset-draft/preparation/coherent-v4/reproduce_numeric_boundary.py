import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, "/path/to/wattweave-plant-tool-service/src")
p = Path("evals/home-energy-plant/langsmith-dataset-draft/preparation/verify_fixtures.py")
s = importlib.util.spec_from_file_location("verify", p)
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
e = json.loads(
    Path(
        "evals/home-energy-plant/langsmith-dataset-draft/preparation/coherent-v4/profiles/general/environment.json"
    ).read_text()
)


class Inspect(m.PlantToolService):
    def _validated_output(self, name, payload):
        errors = list(self._catalog.output_validator(name).iter_errors(payload))
        for error in errors:
            print(list(error.path), error.message)
        return super()._validated_output(name, payload)


engine = m.configure_engine(Path(e["database_path"]))
service = Inspect(
    m.SqlAlchemyPlantFixtureReader(engine),
    m.ContractCatalog.load(),
    clock=lambda: datetime.fromisoformat(e["clock"]),
)
ctx = m.RequestContext(
    user_id="eval", current_plant_id=e["plant_id"], authorized_plant_ids=(e["plant_id"],)
)
probe = m.probes()["yesterday_day"]
service.get_plant_statistics(ctx, {**probe["arguments"], "plantId": e["plant_id"]})
