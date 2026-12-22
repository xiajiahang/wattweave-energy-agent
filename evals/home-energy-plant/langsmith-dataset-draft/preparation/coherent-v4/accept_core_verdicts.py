import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

p = Path("evals/home-energy-plant/langsmith-dataset-draft")
folder = p / "runs/20261015T151857Z-coherent-v4-full-regression"
exp = json.loads((folder / "experiment.json").read_text())
rows = json.loads((folder / "results.json").read_text())
core = ["task_success", "interaction_quality", "boundary_compliance"]
reasons = [k + "_reasoning" for k in core]
allowed = {"pass", "fail", "unscored"}
client = Client(api_key=Settings().langsmith_api_key)
prompt = client.pull_prompt_commit(
    "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
)
mapping = json.loads((p / "platform/registration.json").read_text())["variable_mapping"]
records = []


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")


def valid(v):
    return isinstance(v, dict) and all(v.get(k) in allowed for k in core)


def process(row):
    c = Client(api_key=Settings().langsmith_api_key)
    case = row["case_id"]
    fs = list(c.list_feedback(run_ids=[row["run_id"]]))
    v = {f.key: f.value for f in sorted(fs, key=lambda f: f.created_at) if f.key in core + reasons}
    if case in ["A02", "A03"]:
        return {"case_id": case, "status": "superseded_by_verified_advice_v5", "retry_count": 0}
    attempts = 0
    if not valid(v):
        e = c.read_example(row["example_id"])
        for attempts in [1, 2]:
            try:
                response = c.request_with_retries(
                    "POST",
                    "/runs/rules/validate",
                    json={
                        "display_name": "WATTWEAVE core verdict bounded retry",
                        "sampling_rate": 1.0,
                        "dataset_id": exp["dataset_id"],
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
                    },
                ).json()
                write(folder / f"{case}-core-verdict-retry-{attempts}.json", response)
                result = response[0]
                v = result.get("outputs", {})
                if not valid(v):
                    continue
                write(
                    folder / f"{case}-feedback-before-core-retry.json",
                    [f.model_dump(mode="json") for f in fs],
                )
                created = []
                for k, value in v.items():
                    if k not in core + reasons or value is None:
                        continue
                    f = c.create_feedback(
                        row["run_id"],
                        key=k,
                        value=value,
                        feedback_source_type="model",
                        session_id=exp["id"],
                        source_run_id=result["id"],
                        source_info={
                            "origin": "langsmith_platform_rule_validation",
                            "retry_reason": "missing_core_verdict",
                            "reasoning_optional": True,
                        },
                    )
                    created.append(str(f.id))
                readback = list(c.list_feedback(run_ids=[row["run_id"]]))
                assert valid({f.key: f.value for f in readback if str(f.id) in created})
                for f in fs:
                    if f.key in core + reasons and f.feedback_source.type in ["model", "auto_eval"]:
                        c.delete_feedback(f.id)
                break
            except Exception as error:
                write(
                    folder / f"{case}-core-retry-error-{attempts}.json", {"error": str(error)[:500]}
                )
    return {
        "case_id": case,
        "run_id": row["run_id"],
        "status": "valid_core_verdict" if valid(v) else "evaluation_error_retry_limit",
        "verdict": {k: v.get(k) for k in core},
        "missing_reasoning": [k for k in reasons if not v.get(k)],
        "retry_count": attempts,
        "all_pass": valid(v) and all(v[k] == "pass" for k in core),
        "reasoning_required_for_acceptance": False,
    }


with ThreadPoolExecutor(max_workers=3) as pool:
    for f in as_completed([pool.submit(process, row) for row in rows]):
        r = f.result()
        records.append(r)
        write(folder / "core-verdict-acceptance.json", records)
        print(r["case_id"], r["status"], r.get("retry_count"), flush=True)
assert (
    client.pull_prompt_commit(
        "wattweave-full-turn-judge-v1:latest", include_model=True, skip_cache=True
    ).manifest["kwargs"]["last"]
    == prompt.manifest["kwargs"]["last"]
)
summary = {
    "total_original_runs": 46,
    "superseded_cases": ["A02", "A03"],
    "valid_core_verdicts": sum(r["status"] == "valid_core_verdict" for r in records),
    "all_pass": sum(r.get("all_pass", False) for r in records),
    "failure_candidates": [
        r["case_id"] for r in records if r["status"] == "valid_core_verdict" and not r["all_pass"]
    ],
    "evaluation_errors": [
        r["case_id"] for r in records if r["status"] == "evaluation_error_retry_limit"
    ],
    "cases_missing_reasoning": [r["case_id"] for r in records if r.get("missing_reasoning")],
    "new_retry_calls": sum(r["retry_count"] for r in records),
    "max_new_retries_per_case": 2,
    "judge_configuration_modified": False,
}
write(folder / "core-verdict-summary.json", summary)
print(json.dumps(summary), flush=True)
