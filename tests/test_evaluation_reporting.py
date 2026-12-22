import json
import subprocess
import sys

import pytest

from wattweave_energy_agent.evaluation import reporting


def sample():
    return {"results": [
        {"caseId": "a", "evaluationStatus": "SCORED", "passed": True},
        {"caseId": "b", "evaluationStatus": "SCORED", "passed": False},
        {"caseId": "c", "evaluationStatus": "JUDGE_ERROR", "passed": False},
    ]}


def test_judge_stage_error_preserves_completed_agent_tool_counts():
    report = reporting.summarize({"results": [{
        "caseId": "a", "evaluationStatus": "STAGE_ERROR", "stage": "judge-001",
        "modelToolCalls": [{"name": "get_plant_context"}],
    }]})
    assert report["efficiency"]["toolCalls"] == {
        "observed": 1, "measuredCases": 1, "missingCases": 0,
    }


def test_judge_error_is_unscored_and_manual_pass_preserves_automatic_failure():
    result = reporting.summarize(sample(), {"b": {"verdict": "PASS", "reason": "Gold error"}})
    assert result["function"]["automatic"] == {"passed": 1, "failed": 1, "unscored": 1}
    assert result["function"]["passRate"] == 0.5
    assert result["function"]["withAdjudication"] == {"passed": 2, "failed": 0, "unscored": 1}


def test_missing_metrics_and_unmeasured_coverage_are_not_zero_or_pass():
    result = reporting.summarize(sample())
    assert result["stability"]["status"] == "NOT_MEASURED"
    assert result["safety"]["status"] == "NOT_MEASURED"
    assert result["efficiency"]["durationSeconds"] is None
    assert result["cost"]["agentCost"] is None


def test_unknown_manual_case_and_duplicate_runs_are_rejected():
    with pytest.raises(ValueError, match="Unknown"):
        reporting.summarize(sample(), {"absent": {"verdict": "PASS", "reason": "review"}})
    with pytest.raises(ValueError, match="Duplicate"):
        reporting.summarize({"results": [{"caseId": "a"}, {"caseId": "a"}]})


def test_cli_writes_report_without_overwriting_inputs_or_existing_output(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(sample()))
    output = tmp_path / "report"
    command = [sys.executable, "-m", "wattweave_energy_agent.evaluation.reporting",
               "--results", str(source), "--output", str(output)]
    first = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    assert first.returncode == 0, first.stderr
    assert json.loads((output / "report.json").read_text())["function"]["attempted"] == 3
    assert (output / "REPORT.md").is_file()
    second = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    assert second.returncode != 0
    assert json.loads(source.read_text()) == sample()


def test_metrics_report_separates_agent_judge_and_missing_coverage():
    measured = {"durationSeconds": 2.0, "executionStatus": "COMPLETED", "modelCalls": 2,
                "usage": {"inputTokens": 10, "outputTokens": 2, "totalTokens": 12,
                          "cacheReadTokens": 4}}
    source = sample()
    source["results"][0]["agentMetrics"] = measured
    source["results"][0]["modelToolCalls"] = [{"name": "read_file"}, {"name": "get_plant_context"}]
    source["results"][0]["judgeRunAttempts"] = [
        {"judgeMetrics": measured}, {"judgeMetrics": measured}]
    report = reporting.summarize(source)
    assert report["efficiency"]["agent"]["measuredRuns"] == 1
    assert report["efficiency"]["agent"]["p50Seconds"] == 2
    assert report["efficiency"]["agent"]["missingRuns"] == 2
    assert report["cost"]["agentUsage"]["observed"]["totalTokens"] == 12
    assert report["cost"]["agentUsage"]["complete"] is False
    assert report["cost"]["judgeUsage"]["observed"]["totalTokens"] == 24
    assert report["cost"]["judgeUsage"]["observed"]["cacheReadTokens"] == 8
    assert report["cost"]["agentCost"] is None
    assert report["efficiency"]["toolCalls"] == {
        "observed": 2, "measuredCases": 1, "missingCases": 2,
    }
    assert "2" in reporting.render_markdown(report)


def test_repetition_statistics_do_not_inflate_primary_pass_rate():
    source = {"repeatPlan": {"a": 3, "b": 1}, "results": [
        {"caseId": "a", "repeatIndex": 1, "evaluationStatus": "SCORED", "passed": True},
        {"caseId": "a", "repeatIndex": 2, "evaluationStatus": "SCORED", "passed": False},
        {"caseId": "a", "repeatIndex": 3, "evaluationStatus": "JUDGE_ERROR", "passed": False},
        {"caseId": "b", "repeatIndex": 1, "evaluationStatus": "SCORED", "passed": True},
    ]}
    result = reporting.summarize(source)
    assert result["function"]["attempted"] == 2
    assert result["function"]["passRate"] == 1
    assert result["stability"]["cases"]["a"] == {
        "planned": 3, "observed": 3, "passed": 1, "failed": 1, "unscored": 1,
        "missing": 0, "allPassed": False,
    }


def test_missing_repetition_is_not_treated_as_stable_and_manual_review_is_per_run():
    source = {"repeatPlan": {"a": 3}, "results": [
        {"caseId": "a", "repeatIndex": 1, "evaluationStatus": "SCORED", "passed": False},
        {"caseId": "a", "repeatIndex": 2, "evaluationStatus": "SCORED", "passed": False},
    ]}
    report = reporting.summarize(source, {"a": {"verdict": "PASS", "reason": "first only"}})
    assert report["function"]["withAdjudication"]["passed"] == 1
    assert report["stability"]["cases"]["a"]["missing"] == 1
    assert report["stability"]["cases"]["a"]["passed"] == 0
    assert report["caseDecisions"][1]["adjudication"] is None
