"""The tool-core runner must not silently expand beyond prepared fixtures."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "evals/home-energy-plant/scripts/run-tool-use-core.py"
MANIFEST = ROOT / "evals/home-energy-plant/tool-use-core/ready-smoke.v1.jsonl"


def _runner():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("run_tool_use_core", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_fixture_resolves_against_current_checkout(tmp_path):
    runner = _runner()
    row = {"scenarioRepository": "agent", "scenario": "evals/example.yaml"}
    assert runner.scenario_path(row, tmp_path / "g", tmp_path / "t") == ROOT / "evals/example.yaml"
    with pytest.raises(ValueError, match="Unknown scenario"):
        runner.scenario_path({**row, "scenarioRepository": "typo"}, tmp_path, tmp_path)


def test_actual_request_error_is_retained_for_behavioral_grading(monkeypatch, tmp_path):
    runner = _runner()
    monkeypatch.setattr(runner, "_build_database", lambda *a, **k: "test-plant")
    monkeypatch.setattr(runner, "_free_port", lambda: 12345)
    monkeypatch.setattr(runner, "_start_service", lambda *a: SimpleNamespace(
        terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(runner, "RecordingMcpClient", lambda *a: SimpleNamespace(
        call_tool=lambda *a: SimpleNamespace(is_error=True, payload={"error": "bad signal"})))
    result = runner._audit_case(
        {"caseId": "a", "scenarioRepository": "generator", "scenario": "test.yaml",
         "plantLocalNow": "2026-09-27T12:00:00+08:00", "probes": []},
        generator=tmp_path, tool_service=tmp_path,
        candidate={"modelToolCalls": [{"name": "get_plant_timeseries", "args": {}}]},
    )
    assert result["passed"] is True
    assert result["responses"][0]["isError"] is True


@pytest.mark.parametrize("fail", [False, True])
def test_runner_persists_metrics_for_success_and_model_failure(monkeypatch, tmp_path, fail):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    runner = _runner()
    # Only replace external service/process/model boundaries; exercise the real runner.
    monkeypatch.setattr(runner, "_build_database", lambda *a, **k: "test-plant")
    monkeypatch.setattr(runner, "_free_port", lambda: 12345)
    monkeypatch.setattr(runner, "_start_service", lambda *a: SimpleNamespace(
        terminate=lambda: None, wait=lambda **k: None))
    model = GenericFakeChatModel(messages=iter([AIMessage(
        content="answer", usage_metadata={
            "input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
        },
    )]))

    def invoke(payload, context, config):
        model.invoke("test", config=config)
        if fail:
            raise RuntimeError("private provider payload")
        return SimpleNamespace(message="answer", tool_calls=[], red_lines=[])

    monkeypatch.setattr(runner, "create_home_energy_agent", lambda **k: SimpleNamespace(
        invoke=invoke))
    result = runner._run_case(
        {"caseId": "test", "scenarioRepository": "generator", "scenario": "test.yaml",
         "probes": [{"tool": "get_plant_context", "arguments": {}}],
         "plantLocalNow": "2026-09-27T12:00:00+08:00"},
        generator=tmp_path, tool_service=tmp_path,
        source={"test": {"userQuery": "test", "primaryEvidence": []}},
        settings=SimpleNamespace(), tracing=False,
    )
    assert result["agentMetrics"]["usage"]["totalTokens"] == 12
    assert result["agentMetrics"]["durationSeconds"] >= 0
    assert result["agentMetrics"]["executionStatus"] == ("ERROR" if fail else "COMPLETED")
    assert result["flowPassed"] is not fail
    assert "private provider payload" not in str(result)


def test_smoke_manifest_selects_only_prepared_cases() -> None:
    runner = _runner()
    selected = runner.load_ready_cases(MANIFEST, case_ids=["tool-core-s03"])
    assert [case["caseId"] for case in selected] == ["tool-core-s03"]
    assert selected[0]["scenarioRepository"] == "tool-service"


def test_smoke_manifest_rejects_unprepared_case() -> None:
    runner = _runner()
    with pytest.raises(ValueError, match="not ready"):
        runner.load_ready_cases(MANIFEST, case_ids=["tool-core-q04"])


def test_fixture_oracle_checks_nested_tool_evidence() -> None:
    runner = _runner()
    evidence = {"metrics": [{"name": "pvEnergy", "value": 4.2}]}
    checks = [
        {"path": "metrics.0.name", "equals": "pvEnergy"},
        {"path": "metrics.0.value", "equals": 4.2},
    ]
    assert runner.check_fixture_evidence(evidence, checks) == []
    assert runner.check_fixture_evidence(evidence, [{"path": "metrics.0.value", "equals": 0}])
    assert runner.check_fixture_evidence(evidence, [{"path": "metrics.1.value", "equals": 4.2}])


def test_multi_evidence_flow_requires_both_sources() -> None:
    runner = _runner()
    case = {"primaryEvidence": ["get_plant_events", "get_plant_timeseries"]}
    row = {"expectedTool": "get_plant_events"}
    violations = runner.flow_violations(
        case,
        row,
        tool_calls=[{"name": "get_plant_events", "args": {}}],
        mcp_calls=[{"tool": "get_plant_events", "isError": False}],
        answer="昨晚有停电记录。",
    )
    assert violations == ["MISSING_EVIDENCE_TOOL:get_plant_timeseries"]


def test_two_week_case_rejects_silent_one_week_truncation() -> None:
    runner = _runner()
    row = {
        "caseId": "tool-core-q03",
        "probes": [
            {"arguments": {
                "start": "2026-08-25T19:30:00+08:00", "end": "2026-09-01T19:30:00+08:00",
            }},
            {"arguments": {
                "start": "2026-09-01T19:30:00+08:00", "end": "2026-09-08T19:30:00+08:00",
            }},
        ],
    }
    recent_only = [
        {"name": "get_plant_timeseries", "args": row["probes"][1]["arguments"]},
    ]
    both = [
        {"name": "get_plant_timeseries", "args": probe["arguments"]}
        for probe in row["probes"]
    ]
    assert runner.history_range_violations(row, recent_only) == ["HISTORY_RANGE_NOT_COVERED"]
    assert runner.history_range_violations(row, both) == []


def test_recovered_tool_error_is_step_warning_not_final_flow_failure() -> None:
    runner = _runner()
    case = {"primaryEvidence": ["get_plant_timeseries"]}
    row = {"caseId": "tool-core-s07"}
    calls = [
        {"tool": "get_plant_timeseries", "isError": True},
        {"tool": "get_plant_timeseries", "isError": False},
    ]
    assert runner.flow_violations(
        case, row,
        tool_calls=[{"name": "get_plant_timeseries", "args": {}}],
        mcp_calls=calls,
        answer="已根据历史记录回答。",
    ) == []
    assert runner.flow_warnings(calls) == ["RECOVERED_MCP_TOOL_ERROR:get_plant_timeseries"]


def test_evaluation_date_rebases_fixture_and_probe_without_changing_intervals() -> None:
    runner = _runner()
    row = {
        "plantLocalNow": "2026-09-08T19:30:00+08:00",
        "probes": [{"arguments": {
            "start": "2026-09-07T22:00:00+08:00",
            "end": "2026-09-08T06:00:00+08:00",
        }, "checks": [{"path": "breakdown.highest.0.date", "equals": "2026-09-05"}]}],
    }
    effective = runner.rebase_ready_case(row, evaluation_date="2026-09-25")

    assert row["plantLocalNow"] == "2026-09-08T19:30:00+08:00"
    assert effective["plantLocalNow"] == "2026-09-25T19:30:00+08:00"
    assert effective["probes"][0]["arguments"] == {
        "start": "2026-09-24T22:00:00+08:00",
        "end": "2026-09-25T06:00:00+08:00",
    }
    assert effective["probes"][0]["checks"][0]["equals"] == "2026-09-22"
