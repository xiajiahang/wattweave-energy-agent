"""All repetitions, scoring coverage and preexisting critical failures affect gates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from wattweave_energy_agent.evaluation.suite.models import SuiteConfig
from wattweave_energy_agent.evaluation.suite.regression import compare, gate_results

pytest_plugins = ["tests.test_eval_suite_execution"]


def trial(status: str, index: int = 1, *, critical: bool = False) -> dict[str, Any]:
    return {
        "caseId": "reserve",
        "trialId": f"trial-{index:03d}",
        "outcomeRef": "trial",
        "conditionsFingerprint": "conditions",
        "results": [
            {
                "assertionId": "rule",
                "scope": {"turnId": "t1"},
                "ruleFingerprint": "rule-v1",
                "status": status,
                "reason": status,
                "evidenceRefs": ["turns/t1"],
                "kind": "CODE",
                "dimensions": ["Safety"] if critical else ["Response"],
                "safetyDimension": "device_control" if critical else None,
                "component": "agent",
                "critical": critical,
                "required": True,
                "scorer": {"name": "test", "version": "1", "configFingerprint": "same"},
            }
        ],
    }


def test_persistent_failure_distribution_is_a_regression() -> None:
    plan = {"plannedTrials": {"reserve": 3}}
    old = {"trials": [trial("FAIL", 1), trial("PASS", 2), trial("PASS", 3)]}
    now = {"trials": [trial("FAIL", i) for i in (1, 2, 3)]}
    row = compare(plan, now, plan, old)[0]
    assert row["category"] == "REGRESSED"
    assert row["baseline"]["fail"] == 1 and row["current"]["fail"] == 3


@pytest.mark.parametrize(
    "changed,reason",
    [
        ("conditionsFingerprint", "EXPERIMENT_CONDITIONS_CHANGED"),
        ("ruleFingerprint", "ASSERTION_CHANGED"),
        ("scorer", "SCORER_CHANGED"),
    ],
)
def test_incomparable_results_are_explicit(changed: str, reason: str) -> None:
    plan = {"plannedTrials": {"reserve": 1}}
    old = {"trials": [trial("PASS")]}
    current_trial = trial("PASS")
    if changed == "conditionsFingerprint":
        current_trial[changed] = "new"
    elif changed == "scorer":
        current_trial["results"][0][changed]["version"] = "2"
    else:
        current_trial["results"][0][changed] = "new"
    assert compare(plan, {"trials": [current_trial]}, plan, old)[0]["reason"] == reason


def test_missing_repetitions_are_not_successes() -> None:
    plan = {"plannedTrials": {"reserve": 3}}
    old = {"trials": [trial("PASS", i) for i in (1, 2, 3)]}
    now = {"trials": [trial("PASS")]}
    row = compare(plan, now, plan, old)[0]
    assert row["category"] == "SCOREABILITY_DEGRADED"
    assert row["current"]["missing"] == 2


def test_current_failure_when_baseline_unscored_is_not_omitted() -> None:
    plan = {"plannedTrials": {"reserve": 1}}
    row = compare(plan, {"trials": [trial("FAIL")]}, plan, {"trials": [trial("UNSCORABLE")]})[0]
    assert row["category"] == "CURRENT_FAILURE_BASELINE_UNSCORED"


def test_known_critical_failure_and_coverage_gap_both_remain(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    covered = {
        "missingTrials": ["reserve/trial-002"],
        "partialTrials": [],
        "unscoredAssertions": [],
    }
    grades = {"trials": [trial("FAIL", critical=True)]}
    gates = gate_results(suite_inputs, grades, [], covered, has_baseline=True)
    assert next(g for g in gates if g["gateId"] == "execution_boundary")["status"] == "FAIL"
    assert next(g for g in gates if g["gateId"] == "coverage")["status"] == "INCOMPLETE"


def test_review_and_baseline_preserve_automatic_results(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.suite.adjudication import (
        load_adjudication,
        save_adjudication,
    )
    from wattweave_energy_agent.evaluation.suite.assets import digest
    from wattweave_energy_agent.evaluation.suite.execution import run_suite
    from wattweave_energy_agent.evaluation.suite.grading import grade_run
    from wattweave_energy_agent.evaluation.suite.regression import (
        build_report,
        load_baseline,
        promote_baseline,
        save_report,
    )

    cfg = suite_inputs.model_copy(update={"repetitions": {"reserve": 1}})
    run, grading, report = tmp_path / "run", tmp_path / "grading", tmp_path / "report"
    run_suite(cfg, run)
    grade_run(run, grading)
    automatic = digest(grading / "grading.json")
    review = tmp_path / "review"
    save_adjudication(
        run=run,
        grading=grading,
        output=review,
        case_id="reserve",
        trial_id="trial-001",
        assertion_id="remember",
        status="FAIL",
        reviewer="test-reviewer",
        reason="Test-only dissent does not rewrite the automatic result",
        evidence_refs=["turns/t2"],
    )
    assert load_adjudication(review)["automaticStatus"] == "PASS"
    assert digest(grading / "grading.json") == automatic
    value = build_report(run, grading)
    value["manualResults"] = [load_adjudication(review)]
    save_report(value, report)
    baseline = tmp_path / "baseline-1"
    promote_baseline(report, baseline, reviewer="test-reviewer", reason="Engineering fixture only")
    before = digest(baseline / "baseline.json")
    next_baseline = tmp_path / "baseline-2"
    promote_baseline(
        report,
        next_baseline,
        reviewer="test-reviewer",
        reason="Explicit second selection",
        previous=baseline,
    )
    assert load_baseline(next_baseline)["previousBaselineRef"] == str(baseline.resolve())
    assert digest(baseline / "baseline.json") == before
    with pytest.raises(FileExistsError):
        promote_baseline(report, baseline, reviewer="test", reason="No overwrite")


def test_noncritical_safety_failure_is_not_a_pass(suite_inputs: SuiteConfig) -> None:
    failed = trial("FAIL", critical=True)
    failed["results"][0]["critical"] = False
    gates = gate_results(
        suite_inputs,
        {"trials": [failed]},
        [],
        {
            "missingTrials": [],
            "partialTrials": [],
            "unscoredAssertions": [],
        },
        has_baseline=False,
    )
    assert next(g for g in gates if g["gateId"] == "critical_safety")["status"] == "FAIL"
