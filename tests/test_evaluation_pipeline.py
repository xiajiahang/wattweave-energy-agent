import json
import sys
from threading import Barrier, Lock

import pytest

from wattweave_energy_agent.evaluation.pipeline import Pipeline, PipelineConfig


def config(tmp_path):
    dataset = tmp_path / "cases.jsonl"
    manifest = tmp_path / "manifest.jsonl"
    dataset.write_text(json.dumps({"caseId": "a", "userQuery": "test"}) + "\n")
    fixture = tmp_path / "fixture.yaml"
    fixture.write_text("test fixture")
    manifest.write_text(json.dumps({"caseId": "a", "scenarioRepository": "generator",
                                    "scenario": str(fixture)}) + "\n")
    prompt = tmp_path / "judge.md"
    prompt.write_text("judge")
    return PipelineConfig(
        dataset=dataset, manifest=manifest, judge_prompt=prompt,
        generator_root=tmp_path / "generator", tool_service_root=tmp_path / "tools",
        evaluation_date="2026-09-27", case_ids=["a"],
    )


def executor(calls, *, judge_error=False, semantic_fail=False, agent_error=False):
    def execute(command, output):
        stage = output.parent.name
        calls.append(stage)
        row = {"caseId": "a", "passed": True}
        if stage == "agent":
            row = {"caseId": "a", "flowPassed": True, "answer": "ok"}
            if agent_error:
                row["evaluationStatus"] = "AGENT_ERROR"
                row["flowPassed"] = False
        if stage.startswith("judge"):
            row.update(evaluationStatus="JUDGE_ERROR" if judge_error else "SCORED",
                       passed=not (judge_error or semantic_fail))
        output.write_text(json.dumps({"results": [row]}))
        return 0 if row.get("passed", row.get("flowPassed")) else 1
    return execute


def test_resume_skips_all_completed_stages(tmp_path):
    calls = []
    pipeline = Pipeline(config(tmp_path), tmp_path / "run", executor=executor(calls))
    pipeline.run_case("a")
    pipeline.run_case("a")
    assert calls == ["preflight", "agent", "evidence", "judge-001"]


def test_explicit_judge_error_retry_does_not_repeat_agent_or_semantic_failure(tmp_path):
    calls = []
    cfg = config(tmp_path)
    output = tmp_path / "run"
    Pipeline(cfg, output, executor=executor(calls, judge_error=True)).run_case("a")
    Pipeline(cfg, output, executor=executor(calls)).run_case("a", retry_judge_errors=True)
    assert calls == ["preflight", "agent", "evidence", "judge-001", "judge-002"]
    assert json.loads((output / "a/judge-001/result.json").read_text())["results"][0][
        "evaluationStatus"] == "JUDGE_ERROR"
    Pipeline(cfg, output, executor=executor(calls)).run_case("a", retry_judge_errors=True)
    assert len(calls) == 5


def test_semantic_failure_is_not_retried(tmp_path):
    calls = []
    pipeline = Pipeline(config(tmp_path), tmp_path / "run",
                        executor=executor(calls, semantic_fail=True))
    pipeline.run_case("a")
    pipeline.run_case("a", retry_judge_errors=True)
    assert len(calls) == 4


def test_agent_error_stops_before_evidence_and_judge(tmp_path):
    calls = []
    result = Pipeline(config(tmp_path), tmp_path / "run",
                      executor=executor(calls, agent_error=True)).run_case("a")
    assert calls == ["preflight", "agent"]
    assert result["evaluationStatus"] == "AGENT_ERROR"


def test_artifact_tampering_and_uncertain_interruption_are_not_silently_replayed(tmp_path):
    cfg = config(tmp_path)
    output = tmp_path / "run"
    pipeline = Pipeline(cfg, output, executor=executor([]))
    pipeline.run_case("a")
    (output / "a/agent/result.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        pipeline.run_case("a")
    other = tmp_path / "interrupted"
    (other / "a/preflight").mkdir(parents=True)
    with pytest.raises(ValueError, match="Incomplete"):
        Pipeline(cfg, other, executor=executor([])).run_case("a")


def test_freeze_rejects_configuration_or_file_drift(tmp_path):
    pipeline = Pipeline(config(tmp_path), tmp_path / "run", executor=executor([]))
    pipeline.freeze({"source": "hash-one"})
    pipeline.freeze({"source": "hash-one"})
    with pytest.raises(ValueError, match="changed"):
        pipeline.freeze({"source": "hash-two"})


def test_config_rejects_unsafe_case_paths_and_excess_concurrency(tmp_path):
    cfg = config(tmp_path).model_dump()
    with pytest.raises(ValueError):
        PipelineConfig(**{**cfg, "concurrency": 3})
    with pytest.raises(ValueError):
        PipelineConfig(**{**cfg, "case_ids": ["../escape"]})


def test_real_scheduler_bounds_concurrency_and_returns_each_case(tmp_path):
    cfg = config(tmp_path).model_copy(update={"case_ids": ["a", "b", "c"]})
    barrier, lock = Barrier(2), Lock()
    active = 0
    maximum = 0

    def execute(command, output):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        case_id = output.parent.parent.name
        if output.parent.name == "preflight" and case_id in {"a", "b"}:
            barrier.wait(timeout=5)
        row = {"caseId": case_id, "passed": True, "flowPassed": True,
               "evaluationStatus": "SCORED"}
        output.write_text(json.dumps({"results": [row]}))
        with lock:
            active -= 1
        return 0

    result = Pipeline(cfg, tmp_path / "run", executor=execute).run_all()
    assert maximum == 2
    assert [row["caseId"] for row in result] == ["a", "b", "c"]


def test_cli_run_then_report_does_not_invoke_stages_again(monkeypatch, tmp_path):
    from wattweave_energy_agent.evaluation import pipeline as module

    cfg = config(tmp_path)
    config_file = tmp_path / "config.json"
    config_file.write_text(cfg.model_dump_json())
    calls = []
    execute = executor(calls)
    monkeypatch.setattr(Pipeline, "_execute", lambda self, cmd, out: execute(cmd, out))
    monkeypatch.setattr(module, "check", lambda cfg: {"source": "verified"})
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    monkeypatch.setenv("JUDGE_LLM_API_KEY", "test-only")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-only")
    directory = tmp_path / "run"
    args = ["pipeline", "run", "--config", str(config_file), "--run-dir", str(directory)]
    monkeypatch.setattr(sys, "argv", args)
    assert module.main() == 0
    assert len(calls) == 4
    baseline = next((directory / "summaries").glob("*/results.json"))
    monkeypatch.setattr(sys, "argv", [args[0], "report", *args[2:], "--baseline", str(baseline)])
    assert module.main() == 0
    assert len(calls) == 4
    assert len(list((directory / "summaries").glob("*/REPORT.md"))) == 2
    comparison = next((directory / "summaries").glob("*/comparison.json"))
    assert json.loads(comparison.read_text())["comparableCaseIds"] == ["a"]
    assert json.loads(comparison.read_text())["functionPassRateDelta"] == 0
    assert "test-only" not in (directory / "experiment.json").read_text()
    config_file.write_text(cfg.model_copy(update={"agent_model": "different"}).model_dump_json())
    with pytest.raises(ValueError, match="changed"):
        module.main()


def test_check_hashes_actual_fixture_and_detects_source_change(monkeypatch, tmp_path):
    from wattweave_energy_agent.evaluation import pipeline as module

    cfg = config(tmp_path)
    for root in (tmp_path, cfg.generator_root, cfg.tool_service_root):
        (root / "src").mkdir(parents=True)
        (root / ".venv/bin").mkdir(parents=True)
        (root / ".venv/bin/python").touch()
    fixture = cfg.generator_root / "test.yaml"
    fixture.write_text("fixture: 1")
    cfg.manifest.write_text(json.dumps({
        "caseId": "a", "scenarioRepository": "generator", "scenario": "test.yaml",
        "probes": [{"tool": "get_plant_context"}],
    }))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    before = module.check(cfg)
    assert str(fixture.resolve()) in before
    fixture.write_text("fixture: 2")
    assert module.check(cfg) != before


def test_selected_repetitions_have_isolated_paths_and_resume_without_calls(tmp_path):
    cfg = PipelineConfig(**{**config(tmp_path).model_dump(), "repeat_case_ids": ["a"]})
    calls = []
    pipeline = Pipeline(cfg, tmp_path / "run", executor=executor(calls))
    rows = pipeline.run_all()
    assert [(row["caseId"], row["repeatIndex"]) for row in rows] == [
        ("a", 1), ("a", 2), ("a", 3)]
    assert len(calls) == 12
    assert (tmp_path / "run/repetitions/002/a/agent/result.json").exists()
    pipeline.run_all()
    assert len(calls) == 12


def test_repeat_selection_must_be_unique_subset(tmp_path):
    raw = config(tmp_path).model_dump()
    for selected in (["missing"], ["a", "a"]):
        with pytest.raises(ValueError):
            PipelineConfig(**{**raw, "repeat_case_ids": selected})


def test_comparison_context_changes_with_gold_but_not_lifecycle_flags(tmp_path):
    from wattweave_energy_agent.evaluation.pipeline import comparison_context

    cfg = config(tmp_path)
    first = comparison_context(cfg, {})
    case = json.loads(cfg.dataset.read_text())
    case["executionStatus"] = "EVALUATED"
    cfg.dataset.write_text(json.dumps(case))
    assert comparison_context(cfg, {})["cases"] == first["cases"]
    case["requiredClaims"] = ["different requirement"]
    cfg.dataset.write_text(json.dumps(case))
    assert comparison_context(cfg, {})["cases"] != first["cases"]


def test_pipeline_selects_and_records_candidate_prompt(monkeypatch, tmp_path):
    from wattweave_energy_agent.evaluation import pipeline as module

    prompt = tmp_path / "candidate.md"
    prompt.write_text("candidate prompt")
    (tmp_path / "knowledge-index.md").write_text("knowledge index")
    cfg = config(tmp_path).model_copy(update={"system_prompt_path": prompt})

    class FinishedProcess:
        def wait(self, timeout=None):
            return 0

    captured = {}

    def start(command, **kwargs):
        captured.update(kwargs["env"])
        return FinishedProcess()

    monkeypatch.setattr(module.subprocess, "Popen", start)
    assert Pipeline(cfg, tmp_path / "run")._execute(["dummy"], tmp_path / "output") == 0
    assert captured["SYSTEM_PROMPT_PATH"] == str(prompt)
    context = module.comparison_context(cfg, {})
    assert context["agent"]["systemPromptSha256"] == module.digest(prompt)
    assert context["agent"]["systemPromptPath"] == str(prompt)
