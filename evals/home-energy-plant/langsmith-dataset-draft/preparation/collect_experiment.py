"""Read back business traces, platform scores and human queue membership."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

DIMENSIONS = ("task_success", "interaction_quality", "boundary_compliance")


def collect(folder: Path):
    client = Client(api_key=Settings().langsmith_api_key)
    experiment = json.loads((folder / "experiment.json").read_text())
    rows = json.loads((folder / "results.json").read_text())
    ids = [r["run_id"] for r in rows]
    feedback = list(client.list_feedback(run_ids=ids))
    records = []
    counts = {k: Counter() for k in DIMENSIONS}
    for row in rows:
        items = [f for f in feedback if str(f.run_id) == row["run_id"]]
        grades = {f.key: f.value if f.value is not None else f.score for f in items}
        for key in DIMENSIONS:
            counts[key][str(grades.get(key, "missing"))] += 1
        records.append(
            {
                "case_id": row["case_id"],
                "run_id": row["run_id"],
                "execution_error": row["error"],
                "feedback": [
                    {"key": f.key, "value": f.value, "score": f.score, "comment": f.comment}
                    for f in items
                ],
                "complete": all(key in grades and grades[key] is not None for key in DIMENSIONS)
                and all(
                    isinstance(grades.get(key + "_reasoning"), str)
                    and grades[key + "_reasoning"].strip()
                    for key in DIMENSIONS
                ),
            }
        )
    spans = list(
        client.list_runs(
            project_id=experiment["id"],
            select=[
                "id",
                "name",
                "run_type",
                "parent_run_id",
                "trace_id",
                "reference_example_id",
                "error",
            ],
        )
    )
    roots = [r for r in spans if str(r.id) in ids]
    assert len(roots) == len(ids), "Some business root runs are missing on platform"
    assert all(r.reference_example_id for r in roots)
    assert all(r.parent_run_id is None for r in roots)
    traces = {str(r.trace_id) for r in roots}
    business = [r for r in spans if str(r.trace_id) in traces]
    summary_path = folder / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    queue_members = []
    if summary.get("annotation_queue_id"):
        queue_members = list(client.list_runs_from_annotation_queue(summary["annotation_queue_id"]))
        assert {r["run_id"] for r in rows if not r["error"]} <= {str(r.id) for r in queue_members}
    report = {
        "experiment_id": experiment["id"],
        "runs": len(rows),
        "execution_errors": [r["case_id"] for r in rows if r["error"]],
        "graded_with_reasons": sum(r["complete"] for r in records),
        "pending_or_failed_evaluations": [r["case_id"] for r in records if not r["complete"]],
        "dimension_counts": counts,
        "trace_span_counts": Counter(r.run_type for r in business),
        "root_run_example_links_verified": len(roots),
        "queue_members_verified": len(queue_members),
        "cases": records,
    }
    (folder / "platform-feedback.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    collect(parser.parse_args().folder)
