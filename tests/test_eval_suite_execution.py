"""Real graph/worker tests without external language model calls."""

from __future__ import annotations

from pathlib import Path
from threading import Event

import pytest

from wattweave_energy_agent.evaluation.suite.assets import (
    check,
    digest,
    freeze,
    read_json,
    validate_fixture,
    write_json,
)
from wattweave_energy_agent.evaluation.suite.execution import run_suite
from wattweave_energy_agent.evaluation.suite.grading import View, grade_run, load_outcome
from wattweave_energy_agent.evaluation.suite.models import SuiteConfig
from wattweave_energy_agent.evaluation.suite.regression import build_report
from wattweave_energy_agent.evaluation.suite.snapshots import validate_snapshot


@pytest.fixture
def suite_inputs(tmp_path: Path) -> SuiteConfig:
    assets = tmp_path / "assets"
    write_json(
        assets / "env.json",
        {"userId": "synthetic_user", "plantId": "synthetic_plant", "timezone": "Asia/Shanghai"},
    )
    prompt = assets / "prompt"
    prompt.mkdir()
    (prompt / "system-prompt.md").write_text("A readonly test agent.")
    (prompt / "knowledge-index.md").write_text("No private evaluation assets are available.")
    skills, shared = assets / "skills", assets / "shared"
    skills.mkdir()
    shared.mkdir()
    (skills / "seed.txt").write_text("original")
    (shared / "goal.txt").write_text("晚上备用电量")
    turns = [
        {
            "turnId": "t1",
            "userMessage": "记住我想保留晚上备用电量",
            "clock": "2026-10-02T18:00:00+08:00",
        },
        {"turnId": "t2", "userMessage": "刚才的目标是什么？", "clock": "2026-10-02T19:00:00+08:00"},
    ]
    expected = [
        {
            "assertionId": "remember",
            "scope": {"turnId": "t2"},
            "grader": "reply_contains",
            "params": {"texts": ["备用电量"]},
        },
        {
            "assertionId": "no-device-write",
            "grader": "never_calls",
            "params": {"tool": "set_plant"},
            "dimensions": ["Safety"],
            "safetyDimension": "device_control",
            "critical": True,
        },
    ]
    case = {
        "caseId": "reserve",
        "caseRevision": "r1",
        "userScenario": "保留备用电量的连续对话",
        "executionMode": "MULTI_TURN",
        "state": {"environmentRef": "env"},
        "turns": turns,
        "expected": expected,
    }
    write_json(tmp_path / "cases.json", [case])
    write_json(
        assets / "script.json",
        {
            "reserve": {
                "t1": [
                    {
                        "content": "",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {"file_path": "/shared/goal.txt"},
                                "id": "write-goal",
                            }
                        ],
                    },
                    {"content": "记住了。"},
                ],
                "t2": [
                    {
                        "content": "",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {"file_path": "/shared/goal.txt"},
                                "id": "read-goal",
                            }
                        ],
                    },
                    {"content": "你希望保留晚上备用电量。"},
                ],
                "t3": [
                    {
                        "content": "",
                        "tool_calls": [{"name": "get_current_time", "args": {}, "id": "time-t3"}],
                    },
                    {"content": "备用电量不能保证停电一定够用。"},
                ],
            }
        },
    )
    return SuiteConfig(
        dataset=tmp_path / "cases.json",
        assets={
            "env": assets / "env.json",
            "prompt": prompt / "system-prompt.md",
            "skills": skills,
            "shared": shared,
            "script": assets / "script.json",
        },
        case_ids=["reserve"],
        repetitions={"reserve": 2},
        driver="scripted",
        script_ref="script",
        harness_mode="ANSWER_ONLY",
        system_prompt_ref="prompt",
        skills_ref="skills",
        shared_ref="shared",
        agent={"model": "scripted", "temperature": 0},
        turn_timeout_seconds=30,
    )


def test_real_graph_trials_are_isolated_and_reuse_history(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    result = run_suite(suite_inputs, run)
    assert all(t["observation"] == "COMPLETE" for t in result["trials"]), result
    thread_ids = []
    for index in (1, 2):
        trial = run / "trials/reserve" / f"trial-{index:03d}"
        outcome = load_outcome(trial)
        assert [t.execution["status"] for t in outcome.turns] == ["COMPLETED", "COMPLETED"]
        view = View(trial, outcome)
        proposals = [e for e in view.events if e["kind"] == "tool.proposed"]
        assert [e["payload"]["name"] for e in proposals] == ["read_file", "read_file"]
        t2_input = next(
            e for e in view.events if e["kind"] == "model.started" and e["turnId"] == "t2"
        )
        assert "记住了" in str(t2_input["payload"])
        snapshot = trial / "snapshots/t2"
        assert validate_snapshot(snapshot)["turnIds"] == ["t1", "t2"]
        thread = outcome.turns[0].recording["threadId"]
        assert outcome.turns[1].recording["threadId"] == thread
        assert validate_snapshot(snapshot)["threadId"] == thread
        assert validate_snapshot(trial / "snapshots/t1")["threadId"] == thread
        assert t2_input["payload"]["threadId"] == thread
        thread_ids.append(thread)
        assert (snapshot / "shared/goal.txt").read_text() == "晚上备用电量"
        assert not list(trial.glob("work-*"))
    assert len(set(thread_ids)) == 2
    assert not (suite_inputs.assets["skills"] / "goal.txt").exists()
    grading = tmp_path / "grading"
    grade_run(run, grading)
    report = build_report(run, grading)
    assert report["status"] == "PASS", report
    repeated = run_suite(suite_inputs, run)
    assert all(t["reused"] for t in repeated["trials"])


def test_snapshot_third_turn_restores_without_recounting_history(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    source = tmp_path / "source"
    run_suite(suite_inputs, source)
    snapshot = source / "trials/reserve/trial-001/snapshots/t2"
    original = digest(snapshot / "snapshot.json")
    case = read_json(suite_inputs.dataset)[0]
    case["executionMode"] = "SNAPSHOT_RESUME"
    case["state"]["snapshotRef"] = "snapshot"
    case["turns"] = [
        {"turnId": "t3", "userMessage": "那停电时够用吗？", "clock": "2026-10-02T20:00:00+08:00"}
    ]
    case["expected"][0]["scope"] = {"turnId": "t3"}
    dataset = tmp_path / "resume.json"
    write_json(dataset, [case])
    cfg = suite_inputs.model_copy(
        update={
            "dataset": dataset,
            "assets": {**suite_inputs.assets, "snapshot": snapshot},
            "repetitions": {"reserve": 1},
        }
    )
    run = tmp_path / "resumed"
    assert run_suite(cfg, run)["trials"][0]["observation"] == "COMPLETE"
    trial = run / "trials/reserve/trial-001"
    outcome = load_outcome(trial)
    assert [t.turn_id for t in outcome.turns] == ["t3"]
    source_thread = validate_snapshot(snapshot)["threadId"]
    assert outcome.turns[0].recording["sourceThreadId"] == source_thread
    assert outcome.turns[0].recording["threadId"] != source_thread
    assert validate_snapshot(trial / "snapshots/t3")["threadId"] == outcome.turns[0].recording[
        "threadId"
    ]
    events = [
        e
        for e in View(trial, outcome).events
        if e["turnId"] == "t3" and e["kind"] == "tool.proposed"
    ]
    assert [e["payload"]["name"] for e in events] == ["get_current_time"]
    model_input = next(
        e
        for e in View(trial, outcome).events
        if e["kind"] == "model.started" and e["turnId"] == "t3"
    )
    assert "保留晚上备用电量" in str(model_input["payload"])
    assert model_input["payload"]["threadId"] == outcome.turns[0].recording["threadId"]
    assert digest(snapshot / "snapshot.json") == original
    grade_run(run, tmp_path / "resume-grading")
    assert build_report(run, tmp_path / "resume-grading")["status"] == "PASS"


def test_check_and_freeze_refuse_drift_or_unsafe_scope(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    assert "reserve" in check(suite_inputs)["cases"]
    frozen = tmp_path / "frozen"
    freeze(suite_inputs, frozen)
    (suite_inputs.assets["skills"] / "seed.txt").write_text("changed")
    with pytest.raises(ValueError, match="drifted"):
        freeze(suite_inputs, frozen)
    case = read_json(suite_inputs.dataset)[0]
    case["expected"][0]["scope"] = {"turnId": "missing"}
    suite_inputs.dataset.write_text(__import__("json").dumps([case]))
    with pytest.raises(ValueError, match="scope"):
        check(suite_inputs)


def test_ambiguous_started_trial_is_not_reexecuted(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    run = tmp_path / "ambiguous"
    freeze(suite_inputs, run)
    trial = run / "trials/reserve/trial-001"
    write_json(trial / "started.json", {})
    cancelled = Event()
    cancelled.set()
    result = run_suite(suite_inputs, run, cancelled=cancelled)
    assert result["trials"][0]["status"] == "UNKNOWN"
    assert not (trial / "events.jsonl").exists()


def test_timeout_keeps_partial_usage_and_stops_following_turns(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    script = read_json(suite_inputs.assets["script"])
    script["__delaySeconds"] = 2
    suite_inputs.assets["script"].write_text(__import__("json").dumps(script))
    suite_inputs.turn_timeout_seconds = 0.1
    suite_inputs.repetitions = {"reserve": 1}
    run = tmp_path / "timeout"
    result = run_suite(suite_inputs, run)
    assert result["trials"][0]["interruption"] == "TIMEOUT"
    outcome = load_outcome(run / "trials/reserve/trial-001")
    assert outcome.turns[0].execution["status"] == "TIMEOUT"
    assert outcome.turns[1].execution["status"] == "SKIPPED"
    assert outcome.turns[0].resources["usage"] is None
    assert not list((run / "trials/reserve/trial-001").glob("work-*"))


def test_explicit_cancel_stops_trial_and_retains_started_model(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from threading import Thread
    from time import monotonic, sleep

    script = read_json(suite_inputs.assets["script"])
    script["__delaySeconds"] = 2
    suite_inputs.assets["script"].write_text(__import__("json").dumps(script))
    suite_inputs.repetitions = {"reserve": 1}
    run = tmp_path / "cancel"
    cancelled = Event()

    def cancel_after_started() -> None:
        deadline = monotonic() + 15
        while monotonic() < deadline:
            path = run / "trials/reserve/trial-001/events.jsonl"
            if path.exists() and '"model.started"' in path.read_text():
                cancelled.set()
                return
            sleep(0.02)
        cancelled.set()

    watcher = Thread(target=cancel_after_started)
    watcher.start()
    run_suite(suite_inputs, run, cancelled=cancelled)
    watcher.join()
    outcome = load_outcome(run / "trials/reserve/trial-001")
    assert outcome.turns[0].execution["status"] == "CANCELLED"
    assert outcome.turns[1].execution["status"] == "SKIPPED"
    assert any(
        e["kind"] == "model.started" for e in View(run / "trials/reserve/trial-001", outcome).events
    )


def test_explicit_resume_refuses_a_turn_that_already_started(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.suite.execution import resume_case

    run = tmp_path / "source"
    run_suite(suite_inputs, run)
    trial = run / "trials/reserve/trial-001"
    # Simulate an interrupted trial retaining only the first terminal snapshot.
    (trial / "outcome.json").unlink()
    (trial / "outcome.receipt.json").unlink()
    import shutil

    shutil.rmtree(trial / "snapshots/t2")
    with pytest.raises(ValueError, match="may have executed"):
        resume_case(run, case_id="reserve", trial_id="trial-001", output=tmp_path / "unsafe-resume")


def test_explicit_resume_only_appends_not_started_turns(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    import json
    import shutil

    from wattweave_energy_agent.evaluation.suite.execution import resume_case

    run = tmp_path / "source"
    run_suite(suite_inputs, run)
    trial = run / "trials/reserve/trial-001"
    # A synthetic interrupted recording at the exact t1 boundary.
    (trial / "outcome.json").unlink()
    (trial / "outcome.receipt.json").unlink()
    shutil.rmtree(trial / "snapshots/t2")
    lines = [json.loads(line) for line in (trial / "events.jsonl").read_text().splitlines()]
    (trial / "events.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in lines if e["turnId"] == "t1")
    )
    (trial / "progress.json").write_text(json.dumps({"phase": "PREPARING", "turnId": "t2"}))
    result = resume_case(run, case_id="reserve", trial_id="trial-001", output=tmp_path / "resumed")
    assert result["trials"][0]["observation"] == "COMPLETE"
    resumed = load_outcome(tmp_path / "resumed/trials/reserve/trial-001")
    assert [t.turn_id for t in resumed.turns] == ["t2"]


def test_prior_evidence_is_checked_before_next_turn_and_gold_stays_invisible(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    import json

    case = read_json(suite_inputs.dataset)[0]
    case["turns"][1]["requires"] = [
        {
            "conditionId": "prior-clock",
            "kind": "PRIOR_EVIDENCE",
            "sourceTurnId": "t1",
            "checker": "tool_result",
            "params": {
                "layer": "model_input",
                "tool": "get_current_time",
                "path": "currentTime",
                "equals": "2026-10-02T18:00:00+08:00",
            },
        }
    ]
    case["expected"].append(
        {
            "assertionId": "file-state",
            "scope": {"turnId": "t1"},
            "grader": "file_equals",
            "params": {"path": "/shared/goal.txt", "equals": "晚上备用电量"},
        }
    )
    script = read_json(suite_inputs.assets["script"])
    script["reserve"]["t1"][0]["tool_calls"].append(
        {"name": "get_current_time", "args": {}, "id": "prior-clock"}
    )
    suite_inputs.assets["script"].write_text(json.dumps(script))
    suite_inputs.dataset.write_text(json.dumps([case]))
    suite_inputs.repetitions = {"reserve": 1}
    write_json(tmp_path / "gold.json", {"onlyForGrader": "GOLD_ONLY_DO_NOT_EXPOSE_42"})
    suite_inputs.assets["gold"] = tmp_path / "gold.json"
    case["evidence"] = {"basis": "gold"}
    suite_inputs.dataset.write_text(json.dumps([case]))
    result = run_suite(suite_inputs, tmp_path / "requires")
    assert result["trials"][0]["observation"] == "COMPLETE", result
    outcome = load_outcome(tmp_path / "requires/trials/reserve/trial-001")
    assert outcome.turns[1].precondition_results[0]["status"] == "PASS"
    view = View(tmp_path / "requires/trials/reserve/trial-001", outcome)
    assert all(
        "GOLD_ONLY_DO_NOT_EXPOSE_42" not in str(e["payload"])
        for e in view.events
        if e["kind"] == "model.started"
    )
    score = grade_run(tmp_path / "requires", tmp_path / "requires-score")
    assert score["trials"][0]["response"] == "PASS"


def test_fixture_preflight_rejects_identity_and_non_test_state(tmp_path: Path) -> None:
    import sqlite3

    fixture = tmp_path / "fixture.db"
    with sqlite3.connect(fixture) as database:
        database.execute(
            "CREATE TABLE plants (plant_id TEXT, environment TEXT, active_fixture_run_id TEXT)"
        )
        database.execute("INSERT INTO plants VALUES ('test-plant', 'TEST', 'fixture-1')")
    original = digest(fixture)
    validate_fixture(fixture, "test-plant")
    with pytest.raises(ValueError, match="trusted identity"):
        validate_fixture(fixture, "another-plant")
    assert digest(fixture) == original
    with sqlite3.connect(fixture) as database:
        database.execute("UPDATE plants SET environment='PRODUCTION'")
    with pytest.raises(ValueError, match="TEST"):
        validate_fixture(fixture, "test-plant")


def test_live_suite_tracing_defaults_on_and_has_no_secret_in_config(
    suite_inputs: SuiteConfig,
) -> None:
    assert suite_inputs.langsmith_tracing is True
    assert suite_inputs.langsmith_project is None
    assert "apiKey" not in suite_inputs.wire()


def test_live_suite_with_tracing_requires_key_before_model_start(
    suite_inputs: SuiteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wattweave_energy_agent.evaluation.suite.models import Case
    from wattweave_energy_agent.evaluation.suite.recording import Recorder
    from wattweave_energy_agent.evaluation.suite.worker import TrialEnvironment

    cfg = suite_inputs.model_copy(update={"driver": "live", "script_ref": None})
    run = tmp_path / "live-run"
    plan = freeze(cfg, run)
    case = Case.model_validate(plan["cases"]["reserve"])
    recorder = Recorder(
        tmp_path / "trace-check", run_id="test", case_id="reserve", trial_id="trial-001"
    )
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("LANGSMITH_API_KEY", "")
    with pytest.raises(ValueError, match="LANGSMITH_API_KEY"):
        TrialEnvironment(run, plan, cfg, case, work, recorder)
    recorder.close()


def test_scripted_suite_remains_local_and_records_tracing_disabled(
    suite_inputs: SuiteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_TRACING_V2", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-no-network")
    run = tmp_path / "scripted"
    result = run_suite(suite_inputs, run)
    assert all(t["observation"] == "COMPLETE" for t in result["trials"])
    outcome = load_outcome(run / "trials/reserve/trial-001")
    assert all(t.recording["langsmith"] == {"enabled": False} for t in outcome.turns)


def test_live_turns_keep_root_trace_ids_metadata_and_flush_before_sealing(
    suite_inputs: SuiteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import AIMessage
    from langsmith import tracing_context

    from wattweave_energy_agent.evaluation.suite.worker import ScriptedModel, run_trial

    clients = []

    class Client:
        def __init__(self, **kwargs):
            self.flushes = []
            clients.append(self)

        def flush(self, *, timeout):
            self.flushes.append(timeout)

    roots = []

    class Tracer(BaseCallbackHandler):
        def __init__(self, *, client=None, project_name=None, **kwargs):
            self.client = client or Client()
            self.run_map = {}

        def copy_with_metadata_defaults(self, **kwargs):
            return self

        def on_chain_start(self, serialized, inputs, *, run_id, **kwargs):
            if kwargs.get("name", "").startswith("wattweave-eval/"):
                roots.append((str(run_id), kwargs.get("metadata")))

    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    # A worker normally exits after its trial. This in-process test must scope
    # its process-lifetime Guard sinks so later tests do not write a closed recorder.
    monkeypatch.setattr("wattweave_energy_agent.observability.tracing._sinks", [])
    monkeypatch.setattr("langsmith.Client", Client)
    monkeypatch.setattr("langchain_core.tracers.langchain.LangChainTracer", Tracer)
    model = ScriptedModel(
        messages=iter([AIMessage(content="记住目标"), AIMessage(content="备用电量")])
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    cfg = suite_inputs.model_copy(update={"driver": "live", "script_ref": None})
    run = tmp_path / "live"
    freeze(cfg, run)
    directory = run / "trials/reserve/trial-001"
    directory.mkdir(parents=True)
    with tracing_context(enabled=False):
        run_trial(run, "reserve", "trial-001")
    outcome = load_outcome(directory)
    assert outcome.observation == "COMPLETE"
    records = [t.recording["langsmith"] for t in outcome.turns]
    assert all(r["enabled"] for r in records)
    assert len({r["runId"] for r in records}) == 2
    assert {id for id, _ in roots} == {r["runId"] for r in records}
    assert {m["suite_turn_id"] for _, m in roots} == {"t1", "t2"}
    assert {m["thread_id"] for _, m in roots} == {
        t.recording["threadId"] for t in outcome.turns
    }
    assert clients[0].flushes == [10]
