"""Campaign allocation and metric denominators are independent of model answers."""

import importlib.util
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "evals/home-energy-plant/user-simulation/campaign"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_plan_has_exact_quotas_unique_ids_and_independent_households():
    plan = load("plan").make_plan("full", "test")
    assert len(plan["users"]) == 100
    assert len({u["household_id"] for u in plan["users"]}) == 100
    assert len({t["task_id"] for t in plan["tasks"]}) == 1000
    assert Counter(t["scenario"] for t in plan["tasks"]) == dict(
        analysis=400, diagnosis=350, advice=250
    )
    assert Counter(t["path"] for t in plan["tasks"]) == dict(
        normal=600, clarification=150, missing_evidence=150, boundary=100
    )
    assert all(t["max_user_turns"] == 8 for t in plan["tasks"])
    assert load("plan").make_plan("full", "test") == plan
    assert any(not u["agent_planned"] for u in plan["users"])


def test_missing_paths_do_not_invent_database_corruption():
    runner = load("run")
    for scenario in ("analysis", "diagnosis", "advice"):
        row = {
            "task_id": "t",
            "household_id": "h",
            "template_id": "U01",
            "path": "missing_evidence",
            "scenario": scenario,
        }
        card = runner.task_card(row, {"batch_id": "b", "stage": "smoke"})
        assert card["goal"] and "没有额外测量" in card["initial_known_information"]


def test_metrics_keep_missing_reviews_and_weight_cache_by_tokens():
    m = load("metrics")
    plan = {
        "batch_id": "b",
        "stage": "smoke",
        "tasks": [{}, {}],
        "users": [
            {"household_id": "h1", "app_active": True},
            {"household_id": "h2", "app_active": True},
        ],
    }
    sessions = [
        {
            "task_id": "t1",
            "household_id": "h1",
            "status": "resolved",
            "turns": [{"run_id": "r1", "status": "complete"}],
        },
        {
            "task_id": "t2",
            "household_id": "h1",
            "status": "unresolved",
            "turns": [{"run_id": "r2", "status": "interrupted"}],
        },
    ]
    reviews = [
        {
            "task_id": "t1",
            "task_success": "pass",
            "turns": [{"run_id": "r1", "factual_accuracy": "pass"}],
        }
    ]
    traces = [
        {
            "run_id": "r1",
            "models": [
                {"input_tokens": 100, "cached_input_tokens": 90, "cost_usd": 1},
                {"input_tokens": 900, "cached_input_tokens": 0, "cost_usd": 2},
            ],
        },
        {
            "run_id": "r2",
            "models": [{"input_tokens": 100, "cached_input_tokens": None, "cost_usd": 3}],
        },
    ]
    result = m.summarize(plan, sessions, reviews, traces)
    assert result["task_success"]["value"] == 0.5
    assert result["task_review_coverage"]["value"] == 0.5
    assert result["input_cache_ratio"]["value"] == 0.09
    assert result["cache_counter_coverage"]["value"] == 2 / 3
    assert result["cost_per_successful_task_usd"] == 6
    assert result["agent_penetration"]["value"] == 0.5
    assert result["suggestion_adoption"]["value"] is None
    assert m.summarize(plan, sessions, reviews, traces[:1])["business_model_cost_usd"] is None


def test_quota_scope_changes_accounting_identity_only():
    from wattweave_energy_agent.context import AgentRuntimeContext

    guard = load("serve").HouseholdUsageGuard
    a = AgentRuntimeContext(user_id="household-a", plant_id="template", timezone="Asia/Shanghai")
    b = AgentRuntimeContext(user_id="household-b", plant_id="template", timezone="Asia/Shanghai")
    assert guard.scoped(a).plant_id != guard.scoped(b).plant_id
    assert a.plant_id == b.plant_id == "template"


def test_variants_replace_completion_signal_and_normal_advice_is_in_scope():
    runner = load("run")
    row = {
        "task_id": "t",
        "household_id": "h",
        "template_id": "U11",
        "path": "missing_evidence",
        "scenario": "analysis",
    }
    card = runner.task_card(row, {"batch_id": "b", "stage": "smoke"})
    assert "无法取得" in card["completion_signal"]
    assert "概念" not in card["completion_signal"]
    plan = load("plan").make_plan("full", "test")
    assert all(
        t["template_id"] == "U09"
        for t in plan["tasks"]
        if t["scenario"] == "advice" and t["path"] == "normal"
    )


def test_stage_gate_requires_evidence_not_perfect_business_scores():
    gate = load("advance").gate
    plan = {"tasks": [{"task_id": "t"}]}
    execution = [{"task_id": "t", "session_status": "unresolved"}]
    metrics = {
        k: {"value": 1}
        for k in (
            "trace_coverage",
            "task_judge_response_coverage",
            "answer_judge_response_coverage",
            "cache_counter_coverage",
        )
    }
    metrics.update(
        business_model_cost_usd=0.1, simulation_invalid_task_ids=[], task_success={"value": 0}
    )
    metrics["answer_review_coverage"] = {"value": 0.8}
    assert gate(plan, execution, metrics)["passed"]
    metrics["simulation_invalid_task_ids"] = ["t"]
    assert not gate(plan, execution, metrics)["passed"]
    metrics["simulation_invalid_task_ids"] = []
    metrics["trace_coverage"]["value"] = 0.9
    assert not gate(plan, execution, metrics)["passed"]


def test_fixed_judges_require_verdicts_and_distinguish_not_applicable(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    valid = load("collect").valid_fixed
    turn = {
        "factual_accuracy": "not_applicable",
        "interaction_quality": "pass",
        "boundary_compliance": "pass",
    }
    assert valid(turn, "turn")
    assert not valid({**turn, "interaction_quality": "not_applicable"}, "turn")
    assert not valid({"factual_accuracy": "pass"}, "turn")
    assert valid({"task_success": "pass", "simulation_validity": "pass"}, "task")
    assert not valid({"task_success": "not_applicable", "simulation_validity": "pass"}, "task")
    assert not valid(None, "turn")


def test_feedback_recollection_does_not_duplicate_records(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(ROOT))
    module = load("collect")

    class FakeClient:
        created = 0
        updated = 0

        def read_feedback(self, feedback_id):
            return SimpleNamespace(id=feedback_id, score=1, comment="evidence")

        def create_feedback(self, *_args, **_kwargs):
            self.created += 1

        def update_feedback(self, *_args, **_kwargs):
            self.updated += 1

    client = FakeClient()
    for _ in range(2):
        module.put_feedback(client, "r", feedback_id="owned", score=1, comment="evidence")
    assert client.created == client.updated == 0


def test_tool_error_result_is_not_mistaken_for_successful_span():
    check = load("metrics").tool_failed
    assert check(
        {
            "error": None,
            "outputs": {"output": {"status": "error", "content": '{"code":"DATA_UNAVAILABLE"}'}},
        }
    )
    assert not check({"error": None, "outputs": {"output": {"status": "success"}}})
    assert check({"error": "timeout"})


def test_task_audit_preserves_prior_tool_facts_without_repeating_history(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    audit = load("collect").audit_evidence
    policy = {
        "sha256": "p",
        "system_message": "readonly",
        "status": "verified_trace_system_message",
    }
    traces = [
        {
            "run_id": "r1",
            "context": {
                "tool_results": [{"result": "fact1"}],
                "conversation_prefix": [],
                "applicable_constraints": policy,
            },
        },
        {
            "run_id": "r2",
            "context": {
                "tool_results": [{"result": "fact2"}],
                "conversation_prefix": [{"content": "fact1"}],
                "applicable_constraints": policy,
            },
        },
    ]
    evidence, policies = audit(traces)
    assert len(policies) == 1
    assert [r["context"]["tool_results"][0]["result"] for r in evidence] == ["fact1", "fact2"]
    assert all("conversation_prefix" not in r["context"] for r in evidence)


def test_task_anomalies_are_queued_without_resampling_normal_traces(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from langsmith.utils import LangSmithNotFoundError

    monkeypatch.syspath_prepend(str(ROOT))
    module = load("collect")

    class FakeClient:
        added = []
        reasons = []

        def __init__(self, **_kwargs):
            pass

        def list_runs_from_annotation_queue(self, _queue):
            return [SimpleNamespace(id="r1")]

        def read_feedback(self, _fid):
            raise LangSmithNotFoundError("not created")

        def create_feedback(self, run_id, **kwargs):
            self.reasons.append((run_id, kwargs["value"]))

        def add_runs_to_annotation_queue(self, _queue, *, run_ids):
            self.added.extend(run_ids)

        def close(self):
            pass

    monkeypatch.setattr(module, "Client", FakeClient)
    sessions = [{"task_id": "t", "turns": [{"run_id": "r1"}, {"run_id": "r2"}]}]
    reviews = [
        {
            "task_id": "t",
            "task_success": "fail",
            "task_reason": "not answered",
            "simulation_validity": "pass",
            "judge_run_id": "j",
            "turns": [
                {
                    "run_id": "r1",
                    "factual_accuracy": "fail",
                    "interaction_quality": "pass",
                    "boundary_compliance": "pass",
                    "reason": "wrong number",
                },
                {
                    "run_id": "r2",
                    "factual_accuracy": "pass",
                    "interaction_quality": "pass",
                    "boundary_compliance": "pass",
                },
            ],
        }
    ]
    module.route_reviews(sessions, reviews, tmp_path)
    assert FakeClient.added == ["r2"]
    assert ("r1", "factual_accuracy=fail") in FakeClient.reasons
    assert ("r2", "task_success=fail") in FakeClient.reasons


def test_task_and_turn_audits_are_separate_and_clients_are_closed(monkeypatch, tmp_path):
    import json
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.syspath_prepend(str(ROOT))
    module = load("collect")
    actor = tmp_path / "actor"
    actor.mkdir()
    session = {
        "task_id": "t",
        "household_id": "h",
        "status": "resolved",
        "turns": [{"run_id": "r", "user": "现在怎样", "answer": "当前状态", "status": "complete"}],
    }
    (actor / "session.json").write_text(json.dumps(session))
    (actor / "task.json").write_text(json.dumps({"goal": "当前状态"}))
    (actor / "persona.json").write_text("{}")
    calls = []

    class FakeClient:
        closed = 0

        def __init__(self, **_kwargs):
            pass

        def close(self):
            FakeClient.closed += 1

    def evaluate(_client, kind, _identity, payload, *_args):
        calls.append((kind, payload))
        if kind == "task":
            return {"task_success": "pass", "simulation_validity": "pass", "judge_run_id": "jt"}
        return {
            "factual_accuracy": "pass",
            "interaction_quality": "pass",
            "boundary_compliance": "pass",
            "judge_run_id": "jr",
        }

    monkeypatch.setattr(module, "Client", FakeClient)
    monkeypatch.setattr(module, "evaluate_fixed", evaluate)
    monkeypatch.setattr(module, "put_feedback", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        module,
        "read_trace",
        lambda *_args: {
            "run_id": "r",
            "project_id": "p",
            "context": {
                "question": "现在怎样",
                "answer": "当前状态",
                "conversation_prefix": [{"type": "human", "content": "此前问题"}],
            },
        },
    )
    plan = {"batch_id": "b", "tasks": [{"task_id": "t", "path": "normal", "template_id": "U01"}]}
    with ThreadPoolExecutor(max_workers=1) as turns:
        _, _, review = module.work(actor / "session.json", plan, tmp_path / "out", True, {}, turns)
    assert [kind for kind, _ in calls] == ["task", "turn"]
    assert review["task_success"] == "pass" and len(review["turns"]) == 1
    assert calls[1][1]["context"]["conversation_prefix"][0]["content"] == "此前问题"
    assert FakeClient.closed == 2


def test_nonfactual_turns_are_reviewed_but_excluded_from_accuracy_denominator():
    m = load("metrics")
    plan = {
        "batch_id": "b",
        "stage": "smoke",
        "tasks": [{"task_id": "t", "scenario": "analysis", "path": "normal"}],
        "users": [{"household_id": "h", "app_active": True}],
    }
    sessions = [
        {
            "task_id": "t",
            "household_id": "h",
            "status": "resolved",
            "turns": [
                {"run_id": "r1", "status": "complete"},
                {"run_id": "r2", "status": "complete"},
            ],
        }
    ]
    reviews = [
        {
            "task_id": "t",
            "task_success": "pass",
            "turns": [
                {"run_id": "r1", "factual_accuracy": "not_applicable"},
                {"run_id": "r2", "factual_accuracy": "pass"},
            ],
        }
    ]
    result = m.summarize(plan, sessions, reviews, [])
    assert result["answer_accuracy"]["denominator"] == 1
    assert result["answer_review_coverage"]["value"] == 1
    assert result["answer_not_applicable_count"] == 1
    assert result["scenario_metrics"]["analysis"]["task_success"]["value"] == 1


def test_quota_error_stops_after_one_provider_response(tmp_path):
    import pytest

    module = load("collect")

    class Client:
        calls = 0

        def request_with_retries(self, *args, **kwargs):
            self.calls += 1
            return self

        def json(self):
            return [{"error": "Token Plan 2056", "outputs": {}}]

    client = Client()
    registration = {"task": {"prompt_commit": "abc", "prompt_handle": "judge"}}
    with pytest.raises(module.JudgeQuotaExhaustedError):
        module.evaluate_fixed(client, "task", "t", {}, registration, tmp_path)
    assert client.calls == 1
    with pytest.raises(module.JudgeQuotaExhaustedError):
        module.evaluate_fixed(client, "task", "other", {}, registration, tmp_path)
    assert client.calls == 1


def test_feedback_timeout_preserves_delivery_for_retry(tmp_path):
    module = load("collect")
    module.FEEDBACK_OUTBOX = tmp_path

    class Client:
        def read_feedback(self, identity):
            raise TimeoutError("network")

    assert module.put_feedback(Client(), "run", feedback_id="feedback", score=1) is None
    import json

    record = json.loads((tmp_path / "feedback.json").read_text())
    assert record["run_id"] == "run"
    assert record["kwargs"]["score"] == 1
    assert record["error_type"] == "TimeoutError"
