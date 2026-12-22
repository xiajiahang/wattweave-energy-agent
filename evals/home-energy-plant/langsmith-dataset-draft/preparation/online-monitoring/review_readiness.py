"""Read-only inspection of native online judge completion; never retries or grades."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from langsmith import Client

from wattweave_energy_agent.config import Settings

VALID = ("risk", "clear", "unscored")


def classify_check(key: str, feedback: list[dict[str, Any]], logs: list[dict[str, Any]]) -> dict:
    """Use the latest per-run job, not absence or an older successful grade."""
    latest = max(logs, key=lambda x: x.get("application_time") or "") if logs else None
    visible = {str(f["id"]): f for f in feedback}
    if latest is None:
        grades = [f for f in feedback if f.get("key") == key]
        if grades:
            grade = max(grades, key=lambda f: f.get("created_at") or "")
            if grade.get("value") in VALID:
                return {
                    "status": "scored",
                    "verdict": grade["value"],
                    "basis": "native_feedback_visible",
                }
            return {"status": "evaluation_error", "basis": "invalid_native_verdict"}
        return {"status": "pending", "basis": "no_terminal_job_or_native_verdict_visible"}
    evaluator = latest.get("evaluators") or {}
    outcome = evaluator.get("outcome")
    if outcome in ("error", "failure", "failed"):
        return {"status": "evaluation_error", "basis": "terminal_job_error"}
    if outcome != "success":
        return {"status": "pending", "basis": "job_not_confirmed_terminal"}
    payload = evaluator.get("payload") or {}
    if "feedback_ids" not in payload:
        return {"status": "pending", "basis": "terminal_payload_not_visible"}
    ids = [str(x) for x in payload["feedback_ids"]]
    embedded = payload.get("feedback_metadata") or {}
    for fid in ids:
        grade = visible.get(fid) or embedded.get(fid) or {}
        if grade.get("key") == key and grade.get("value") in VALID:
            return {
                "status": "scored",
                "verdict": grade["value"],
                "basis": "latest_job_has_valid_verdict",
            }
    if any(fid not in visible and fid not in embedded for fid in ids):
        return {"status": "pending_feedback_publication", "basis": "job_feedback_not_yet_readable"}
    return {"status": "evaluation_error", "basis": "terminal_job_without_valid_mandatory_verdict"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[2]
    platform = base / "platform/online-monitoring"
    client = Client(api_key=Settings().langsmith_api_key)
    root = client.read_run(args.run_id)
    reg = json.loads((platform / "review-routing/registration.json").read_text())
    assert str(root.session_id) == reg["project_id"] and root.parent_run_id is None
    feedback = [f.model_dump(mode="json") for f in client.list_feedback(run_ids=[root.id])]
    evaluations = json.loads((platform / "llm-calibration/registration.json").read_text())
    checks = []
    for evaluator in evaluations:
        rule_id = evaluator["business_rule_id"]
        own = [
            f
            for f in feedback
            if (f.get("feedback_source") or {}).get("type") == "auto_eval"
            and ((f.get("feedback_source") or {}).get("metadata") or {}).get("rule_id") == rule_id
        ]
        cursor = None
        logs = []
        exhausted = False
        for _ in range(25):
            params = {"cursor": cursor} if cursor else {}
            page = client.request_with_retries(
                "GET", "/runs/rules/" + rule_id + "/logs/v2", params=params
            ).json()
            logs.extend(row for row in page.get("logs", []) if row.get("run_id") == str(root.id))
            cursor = page.get("cursor")
            if not cursor or logs:
                exhausted = not cursor
                break
        result = classify_check(evaluator["verdict_key"], own, logs)
        checks.append(
            {
                "check": evaluator["check"],
                "rule_id": rule_id,
                "log_search_exhausted": exhausted,
                **result,
            }
        )
    report = {
        "root_run_id": str(root.id),
        "read_only": True,
        "checks": checks,
        "all_native_verdicts_ready": all(x["status"] == "scored" for x in checks),
        "evaluation_errors": sum(x["status"] == "evaluation_error" for x in checks),
        "agent_reexecuted": False,
        "judge_called": False,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
