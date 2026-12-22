"""Read native Feedback only; no Judge retries, model calls or feedback mutation."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

PACKAGE = Path(__file__).resolve().parents[1]
CORE = ("task_success", "interaction_quality", "boundary_compliance")


def main(pointer_name="baseline-latest.json"):
    pointer = json.loads((PACKAGE / "platform/dataset-curation" / pointer_name).read_text())
    folder = Path(pointer["folder"])
    result_file = folder / "results.json"
    results = json.loads(result_file.read_text()) if result_file.exists() else []
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        started = len(results)
        if not results and pointer.get("experiment_id"):
            cases = {
                str(example.id): example.metadata["case_id"]
                for example in client.list_examples(dataset_id=pointer["dataset_id"])
            }
            live = list(client.list_runs(project_id=pointer["experiment_id"], is_root=True))
            started = len(live)
            results = [
                {
                    "case_id": cases[str(run.reference_example_id)],
                    "run_id": str(run.id),
                    "error": run.error,
                }
                for run in live
                if run.end_time is not None
            ]

        def read_feedback(result):
            reader = Client(api_key=client.api_key, auto_batch_tracing=False)
            try:
                return list(reader.list_feedback(run_ids=[result["run_id"]]))
            finally:
                reader.close()

        # Native batch writes share timestamps; per-run reads avoid unstable cross-page ordering.
        with ThreadPoolExecutor(max_workers=4) as pool:
            feedback = [item for batch in pool.map(read_feedback, results) for item in batch]
        rows = []
        for result in results:
            selected = sorted(
                (f for f in feedback if str(f.run_id) == result["run_id"]),
                key=lambda f: f.created_at,
            )
            verdict = {f.key: f.value for f in selected}
            missing = [key for key in CORE if verdict.get(key) not in ("pass", "fail", "unscored")]
            rows.append(
                {
                    "case_id": result["case_id"],
                    "run_id": result["run_id"],
                    "business_error": bool(result["error"]),
                    "feedback": verdict,
                    "missing_verdicts": missing,
                    "all_pass": not missing and all(verdict[key] == "pass" for key in CORE),
                    "valid_verdict": not missing,
                }
            )
        summary = {
            "experiment_id": pointer.get("experiment_id"),
            "business_runs_observed": len(results),
            "business_runs_started": started,
            "business_errors": [r["case_id"] for r in rows if r["business_error"]],
            "valid_verdicts": sum(r["valid_verdict"] for r in rows),
            "all_pass": sum(r["all_pass"] for r in rows),
            "pending_or_invalid_judge": [r["case_id"] for r in rows if not r["valid_verdict"]],
            "failure_candidates": [
                r["case_id"]
                for r in rows
                if r["valid_verdict"] and any(r["feedback"][key] == "fail" for key in CORE)
            ],
            "unscored_cases": [
                r["case_id"]
                for r in rows
                if r["valid_verdict"] and any(r["feedback"][key] == "unscored" for key in CORE)
            ],
            "read_only": True,
            "judge_retries_by_project": 0,
        }
        for filename, obj in (("judge-readback.json", rows), ("judge-summary.json", summary)):
            (folder / filename).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pointer",
        choices=("baseline-latest.json", "stability-latest.json"),
        default="baseline-latest.json",
    )
    main(parser.parse_args().pointer)
