"""Human review references an automatic result; it never replaces that result."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from wattweave_energy_agent.evaluation.suite.assets import digest, read_json, write_json
from wattweave_energy_agent.evaluation.suite.grading import View, load_outcome
from wattweave_energy_agent.evaluation.suite.regression import load_grading


def save_adjudication(
    *,
    run: Path,
    grading: Path,
    output: Path,
    case_id: str,
    trial_id: str,
    assertion_id: str,
    status: str,
    reviewer: str,
    reason: str,
    evidence_refs: list[str],
) -> dict[str, Any]:
    if status not in {"PASS", "FAIL", "UNSCORABLE"} or not reviewer.strip() or not reason.strip():
        raise ValueError("Review requires valid status, reviewer and rationale")
    score = load_grading(run, grading)
    trial = next(t for t in score["trials"] if t["caseId"] == case_id and t["trialId"] == trial_id)
    original = next(r for r in trial["results"] if r["assertionId"] == assertion_id)
    root = run / trial["outcomeRef"]
    view = View(root, load_outcome(root))
    valid = {e["_ref"] for e in view.events} | {f"turns/{t}" for t in view.turns}
    if not evidence_refs or set(evidence_refs) - valid:
        raise ValueError("Review evidence references do not resolve in its Outcome")
    value = {
        "schemaVersion": "1.0.0",
        "runRef": str(run.resolve()),
        "gradingRef": str(grading.resolve()),
        "gradingHash": digest(grading / "grading.json"),
        "caseId": case_id,
        "trialId": trial_id,
        "assertionId": assertion_id,
        "scope": original["scope"],
        "automaticStatus": original["status"],
        "status": status,
        "reviewer": reviewer,
        "reason": reason,
        "evidenceRefs": evidence_refs,
        "reviewedAt": datetime.now(UTC).isoformat(),
    }
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "adjudication.json", value)
    write_json(output / "adjudication.receipt.json", {"hash": digest(output / "adjudication.json")})
    return value


def load_adjudication(directory: Path) -> dict[str, Any]:
    value = read_json(directory / "adjudication.json")
    if read_json(directory / "adjudication.receipt.json")["hash"] != digest(
        directory / "adjudication.json"
    ):
        raise ValueError("Adjudication hash mismatch")
    run, grading = Path(value["runRef"]), Path(value["gradingRef"])
    load_grading(run, grading)
    if digest(grading / "grading.json") != value["gradingHash"]:
        raise ValueError("Review refers to a different grading version")
    return dict(value)
