"""Publish one numeric chart projection per root Run; preserve raw Judge feedback."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from langsmith import Client

from wattweave_energy_agent.config import Settings

CORE = ("task_success", "interaction_quality", "boundary_compliance")


def project(feedback):
    """Latest valid verdict per dimension; missing/N/A never becomes a pass."""
    selected = {}
    for item in sorted(feedback, key=lambda x: (x.created_at, str(x.id))):
        if item.key in (*CORE, "tool_arguments") and item.value in (
            "pass",
            "fail",
            "unscored",
            "not_applicable",
        ):
            selected[item.key] = item
    result = {}
    for key in (*CORE, "tool_arguments"):
        item = selected.get(key)
        if item is not None and item.value in ("pass", "fail"):
            result[f"core_{key}_pass_rate"] = {
                "score": int(item.value == "pass"),
                "sources": [str(item.id)],
                "verdict": item.value,
            }
    if all(key in selected and selected[key].value in ("pass", "fail") for key in CORE):
        score = int(all(selected[key].value == "pass" for key in CORE))
        result["core_all_pass_rate"] = {
            "score": score,
            "sources": [str(selected[key].id) for key in CORE],
            "verdict": "pass" if score else "fail",
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, action="append", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    api_key = Settings().langsmith_api_key
    for folder in args.folder:
        experiment = json.loads((folder / "experiment.json").read_text())
        eid = experiment["id"]
        rows = json.loads((folder / "results.json").read_text())
        assert len(rows) == 46 and len({row["run_id"] for row in rows}) == 46

        def publish(row, experiment_id=eid):
            client = Client(api_key=api_key, auto_batch_tracing=False)
            try:
                raw = list(client.list_feedback(run_ids=[row["run_id"]]))
                original = {
                    str(f.id): (f.key, f.value, f.score, f.comment, f.feedback_source)
                    for f in raw
                    if not f.key.startswith("core_")
                }
                projected = project(raw)
                records = []
                for key, data in projected.items():
                    fid = str(uuid5(NAMESPACE_URL, f"wattweave-core-charts-v1:{row['run_id']}:{key}"))
                    comment = (
                        "Numeric chart projection, not a new Judge judgment. "
                        "One latest valid verdict per root Run and dimension; pass=1, fail=0. "
                        f"Original feedback IDs: {', '.join(data['sources'])}. "
                        "Tool N/A and unscored excluded. Original feedback/source preserved."
                    )
                    existing = [f for f in raw if f.key == key]
                    if args.apply:
                        if existing:
                            assert len(existing) == 1 and str(existing[0].id) == fid
                            client.request_with_retries(
                                "PATCH", "/feedback/" + fid, json={"value": None}
                            )
                            client.update_feedback(
                                fid, score=data["score"], comment=comment
                            )
                        else:
                            client.create_feedback(
                                row["run_id"],
                                key=key,
                                score=data["score"],
                                session_id=experiment_id,
                                feedback_id=fid,
                                comment=comment,
                                feedback_source_type="api",
                                feedback_config={"type": "continuous", "min": 0, "max": 1},
                                source_info={
                                    "origin": "wattweave-core-charts-v1",
                                    "policy": "latest_valid_per_root",
                                    "case_id": row["case_id"],
                                },
                            )
                    records.append({"key": key, "feedback_id": fid, **data})
                if args.apply:
                    after = {str(f.id): f for f in client.list_feedback(run_ids=[row["run_id"]])}
                    for item in records:
                        actual = after[item["feedback_id"]]
                        assert actual.score == item["score"] and actual.value is None
                    for fid, expected in original.items():
                        actual = after[fid]
                        assert (
                            actual.key,
                            actual.value,
                            actual.score,
                            actual.comment,
                            actual.feedback_source,
                        ) == expected
                return {
                    "case_id": row["case_id"],
                    "run_id": row["run_id"],
                    "metrics": records,
                    "readback_verified": args.apply,
                    "raw_feedback_preserved": True,
                }
            finally:
                client.close()

        receipts = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            for receipt in pool.map(publish, rows):
                receipts.append(receipt)
                (folder / "core-chart-metrics.json").write_text(
                    json.dumps(
                        {
                            "experiment_id": eid,
                            "complete": len(receipts) == 46,
                            "applied": args.apply,
                            "cases": receipts,
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n"
                )
                print(eid, receipt["case_id"], "verified" if args.apply else "preview", flush=True)


if __name__ == "__main__":
    main()
