from copy import deepcopy

from wattweave_energy_agent.evaluation.comparison import compare_results


def experiment(rows):
    return {"results": rows, "comparisonContext": {
        "conditions": {"clock": "2026-09-27", "judge": "v1"},
        "cases": {row["caseId"]: "gold-and-fixture" for row in rows},
        "agent": {"prompt": "v1"},
    }}


def row(case, passed):
    return {"caseId": case, "evaluationStatus": "SCORED", "passed": passed}


def test_added_cases_are_not_in_common_case_delta():
    baseline = experiment([row("a", False), row("removed", True)])
    current = experiment([row("a", True), row("new", True)])
    current["comparisonContext"]["agent"]["prompt"] = "v2"
    result = compare_results(baseline, current)
    assert result["comparableCaseIds"] == ["a"]
    assert result["addedCaseIds"] == ["new"]
    assert result["removedCaseIds"] == ["removed"]
    assert result["functionPassRateDelta"] == 1
    assert result["changedAgentFactors"] == ["prompt"]


def test_changed_gold_and_unknown_historical_metadata_block_quantitative_claims():
    baseline = experiment([row("a", False)])
    current = deepcopy(baseline)
    current["comparisonContext"]["cases"]["a"] = "new-gold"
    result = compare_results(baseline, current)
    assert result["comparableCaseIds"] == []
    assert result["functionPassRateDelta"] is None
    assert result["excluded"]["a"] == "GOLD_OR_FIXTURE_CHANGED"
    baseline.pop("comparisonContext")
    assert compare_results(baseline, current)["excluded"]["a"] == "MISSING_COMPARISON_CONTEXT"


def test_changed_clock_blocks_comparison_and_unscored_is_not_a_failure():
    baseline = experiment([row("a", True)])
    current = deepcopy(baseline)
    current["comparisonContext"]["conditions"]["clock"] = "2026-09-28"
    assert compare_results(baseline, current)["excluded"]["a"] == "CONDITIONS_CHANGED"
    current = deepcopy(baseline)
    current["results"][0].update(evaluationStatus="JUDGE_ERROR", passed=False)
    result = compare_results(baseline, current)
    assert result["functionPassRateDelta"] is None
    assert result["current"]["function"]["automatic"]["unscored"] == 1


def test_efficiency_delta_only_uses_paired_available_successful_measurements():
    baseline = experiment([row("a", True), row("b", True)])
    current = deepcopy(baseline)
    baseline["results"][0]["agentMetrics"] = {"durationSeconds": 10, "usage": None}
    current["results"][0]["agentMetrics"] = {"durationSeconds": 4, "usage": None}
    current["results"][1]["agentMetrics"] = {"durationSeconds": 99, "usage": None}
    result = compare_results(baseline, current)
    assert result["pairedMetrics"]["durationSeconds"] == {
        "caseIds": ["a"], "baselineMean": 10, "currentMean": 4, "delta": -6,
    }
    assert result["pairedMetrics"]["totalTokens"]["delta"] is None
