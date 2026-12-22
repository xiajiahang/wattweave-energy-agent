import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

p = Path("evals/home-energy-plant/langsmith-dataset-draft")
prep = json.loads((p / "platform/coherent-v4-preparation-latest.json").read_text())
folder = Path(prep["folder"])
exp = json.loads((folder / "experiment.json").read_text())
c = Client(api_key=Settings().langsmith_api_key)
examples = {
    str(e.id): e.metadata["case_id"] for e in c.list_examples(dataset_id=prep["dataset_id"])
}
runs = list(c.list_runs(project_id=exp["id"], is_root=True, limit=100))
def read_feedback(run):
    client = Client(api_key=Settings().langsmith_api_key)
    return list(client.list_feedback(run_ids=[run.id]))


with ThreadPoolExecutor(max_workers=4) as pool:
    feedback = [item for batch in pool.map(read_feedback, runs) for item in batch]
keys = [
    "task_success",
    "task_success_reasoning",
    "interaction_quality",
    "interaction_quality_reasoning",
    "boundary_compliance",
    "boundary_compliance_reasoning",
]
rows = []
for r in runs:
    fs = {}
    for f in sorted((x for x in feedback if x.run_id == r.id), key=lambda x: x.created_at):
        fs[f.key] = f.value
    missing = [k for k in keys if not fs.get(k)]
    rows.append(
        {
            "case_id": examples.get(str(r.reference_example_id)),
            "run_id": str(r.id),
            "finished": r.end_time is not None,
            "error": r.error,
            "feedback": fs,
            "missing_fields": missing,
            "schema_complete": not missing,
        }
    )
for name, obj in [
    ("live-progress.json", rows),
    ("feedback-readback.json", [x.model_dump(mode="json") for x in feedback]),
]:
    (folder / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")
print(
    json.dumps(
        {
            "started": len(rows),
            "finished": sum(x["finished"] for x in rows),
            "business_errors": [(x["case_id"], x["error"]) for x in rows if x["error"]],
            "complete_judges": sum(x["schema_complete"] for x in rows),
            "judged_failures": [
                (
                    x["case_id"],
                    {k: v for k, v in x["feedback"].items() if k in keys and v == "fail"},
                )
                for x in rows
                if any(x["feedback"].get(k) == "fail" for k in keys)
            ],
        },
        ensure_ascii=False,
    ),
    flush=True,
)
