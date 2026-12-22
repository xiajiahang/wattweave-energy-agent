import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from jsonschema import Draft202012Validator
from langsmith import Client

from wattweave_energy_agent.config import Settings

p = Path("evals/home-energy-plant/langsmith-dataset-draft")
prep = json.loads((p / "platform/coherent-v4-preparation-latest.json").read_text())
folder = Path(prep["folder"])
exp = json.loads((folder / "experiment.json").read_text())
rows = json.loads((folder / "results.json").read_text())
mapping = json.loads((p / "platform/registration.json").read_text())["variable_mapping"]
schema = json.loads((p / "platform/judge-output.schema.json").read_text())
validator = Draft202012Validator(schema)
c = Client(api_key=Settings().langsmith_api_key)
refs = {str(e.id): e for e in c.list_examples(dataset_id=prep["dataset_id"])}
prompt = c.pull_prompt_commit(
    "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
)
assert prompt.commit_hash == exp["judge_prompt_commit"]
records = []


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


def process(row):
    client = Client(api_key=Settings().langsmith_api_key)
    case = row["case_id"]
    old = list(client.list_feedback(run_ids=[row["run_id"]]))
    values = {f.key: f.value for f in old if f.key in schema["properties"]}
    if validator.is_valid(values):
        return {"case_id": case, "status": "native_complete_no_retry"}
    if case in ["A02", "A03"]:
        return {
            "case_id": case,
            "status": "deferred_precondition_gap",
            "missing_fields": [k for k in schema["required"] if not values.get(k)],
        }
    e = refs[row["example_id"]]
    for attempt in [1, 2]:
        body = {
            "display_name": "WATTWEAVE Full-turn Judge v1 — structural retry",
            "sampling_rate": 1.0,
            "dataset_id": prep["dataset_id"],
            "evaluators": [
                {
                    "structured": {
                        "hub_ref": "wattweave-full-turn-judge-v1:" + prompt.commit_hash,
                        "variable_mapping": mapping,
                    }
                }
            ],
            "test_inputs": e.inputs,
            "test_outputs": row["outputs"],
            "test_reference_outputs": e.outputs,
        }
        response = client.request_with_retries("POST", "/runs/rules/validate", json=body).json()
        write(folder / f"{case}-judge-structural-retry-{attempt}.json", response)
        result = response[0]
        verdict = result.get("outputs")
        print("STRUCTURE", case, attempt, validator.is_valid(verdict), flush=True)
        if validator.is_valid(verdict):
            break
    if not validator.is_valid(verdict):
        return {
            "case_id": case,
            "status": "judge_structure_error_after_two_retries",
            "agent_rerun": False,
        }
    # Re-read before replacement; preserve all human/API notes.
    old = list(client.list_feedback(run_ids=[row["run_id"]]))
    write(
        folder / f"{case}-feedback-before-structural-retry.json",
        [x.model_dump(mode="json") for x in old],
    )
    created = []
    for key, value in verdict.items():
        f = client.create_feedback(
            row["run_id"],
            key=key,
            value=value,
            feedback_source_type="model",
            session_id=exp["id"],
            source_run_id=result["id"],
            source_info={
                "rule_id": "6202fd82-c792-57b3-b8b4-76d7f129ad00",
                "origin": "langsmith_platform_rule_validation",
                "retry_reason": "missing_required_structured_output_fields",
                "judge_prompt_commit": prompt.commit_hash,
                "agent_rerun": False,
            },
        )
        created.append(str(f.id))
    remote = list(client.list_feedback(run_ids=[row["run_id"]]))
    assert {x.key: x.value for x in remote if str(x.id) in created} == verdict
    for f in old:
        if f.key in schema["properties"] and f.feedback_source.type in ["auto_eval", "model"]:
            client.delete_feedback(f.id)
    return {
        "case_id": case,
        "status": "complete_structural_retry",
        "judge_run_id": result["id"],
        "outputs": verdict,
        "feedback_ids": created,
        "agent_rerun": False,
    }


with ThreadPoolExecutor(max_workers=2) as pool:
    futures = {pool.submit(process, row): row["case_id"] for row in rows}
    for future in as_completed(futures):
        try:
            record = future.result()
        except Exception as error:
            record = {
                "case_id": futures[future],
                "status": "judge_retry_execution_error",
                "error": str(error)[:500],
            }
        records.append(record)
        write(folder / "judge-structural-retries.json", records)
        print("CASE_DONE", record["case_id"], record["status"], flush=True)
after = c.pull_prompt_commit("wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True)
assert after.manifest["kwargs"]["last"] == prompt.manifest["kwargs"]["last"]
print("JUDGE_RETRIES_DONE", flush=True)
