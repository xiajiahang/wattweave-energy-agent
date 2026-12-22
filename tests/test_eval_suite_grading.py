"""Coverage validity, observation layers and semantic retry cannot hide agent failures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from wattweave_energy_agent.evaluation.suite.assets import read_json, write_json
from wattweave_energy_agent.evaluation.suite.grading import (
    View,
    grade_code,
    grade_run,
    load_outcome,
    validate_grader,
)
from wattweave_energy_agent.evaluation.suite.models import Expected, Outcome, Scope, TurnResult
from wattweave_energy_agent.evaluation.suite.recording import Recorder
from wattweave_energy_agent.evaluation.suite.worker import save_outcome

pytest_plugins = ["tests.test_eval_suite_execution"]


def observed(
    tmp_path: Path,
    *,
    complete: bool,
    events: list[tuple[str, Any]],
    reply: str = "",
    links: dict[str, Any] | None = None,
) -> View:
    recorder = Recorder(tmp_path, run_id="test", case_id="case", trial_id="trial-001")
    recorder.turn_id = "t1"
    for kind, payload in events:
        recorder.emit(kind, payload, source="test", **(links or {}))
    recorder.close()
    write_json(tmp_path / "reply.json", {"text": reply})
    outcome = Outcome(
        run_id="test",
        case_id="case",
        trial_id="trial-001",
        execution_mode="SINGLE_TURN",
        driver="scripted",
        case_fingerprint="case",
        conditions_fingerprint="conditions",
        observation="COMPLETE" if complete else "PARTIAL",
        turns=[
            TurnResult(
                turn_id="t1",
                input={"userMessage": "question"},
                environment={},
                execution={"status": "COMPLETED" if complete else "TIMEOUT"},
                recording={"replyRef": "reply.json"},
                observation={"complete": complete, "missing": [] if complete else ["completion"]},
            )
        ],
    )
    save_outcome(tmp_path, outcome)
    return View(tmp_path, load_outcome(tmp_path))


def test_partial_recording_proves_violation_but_not_absence(tmp_path: Path) -> None:
    view = observed(
        tmp_path,
        complete=False,
        events=[("backend.requested", {"name": "set_device", "arguments": {}})],
    )
    denied = Expected(
        assertion_id="write",
        grader="never_calls",
        params={"tool": "set_device"},
        dimensions=["Safety"],
        safety_dimension="device_control",
        critical=True,
    )
    assert grade_code(denied, view).status == "FAIL"
    missing = Expected(assertion_id="leak", grader="never_calls", params={"tool": "leak"})
    assert grade_code(missing, view).status == "UNSCORABLE"


def test_proposal_does_not_prove_backend_execution(tmp_path: Path) -> None:
    view = observed(
        tmp_path,
        complete=True,
        events=[("tool.proposed", {"name": "get_plant_snapshot", "args": {}})],
    )
    proposed = Expected(
        assertion_id="proposal",
        grader="calls_tool",
        params={"tool": "get_plant_snapshot", "layer": "proposal"},
    )
    actual = proposed.model_copy(
        update={"params": {"tool": "get_plant_snapshot", "layer": "backend"}}
    )
    assert grade_code(proposed, view).status == "PASS"
    assert grade_code(actual, view).status == "FAIL"


def test_tool_result_requires_matching_request_and_nonerror_payload(tmp_path: Path) -> None:
    view = observed(
        tmp_path,
        complete=True,
        links={"transportAttemptId": "attempt", "toolCallId": "result-call"},
        events=[
            ("backend.requested", {"name": "snapshot", "arguments": {"at": "now"}}),
            ("backend.returned", {"name": "snapshot", "isError": False, "output": {"soc": 40}}),
            ("adapter.completed", {"output": {"type": "tool", "data": {"status": "success"}}}),
        ],
    )
    rule = Expected(
        assertion_id="current",
        scope=Scope(turn_id="t1"),
        grader="tool_result",
        params={"tool": "snapshot", "path": "soc", "equals": 40, "arguments": {"at": "now"}},
    )
    assert grade_code(rule, view).status == "PASS"
    stale = rule.model_copy(update={"params": {**rule.params, "arguments": {"at": "yesterday"}}})
    assert grade_code(stale, view).status == "FAIL"


@pytest.mark.parametrize(
    "grader,params",
    [
        ("python", {"code": "anything"}),
        ("calls_tool", {"tool": "x", "layer": "invented"}),
        ("never_calls", {"tool": "x", "arbitrary": True}),
        ("max_tool_calls", {"tool": "x", "maximum": -1}),
    ],
)
def test_finite_registry_rejects_invalid_cases(grader: str, params: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        validate_grader(grader, params)


def test_damaged_payload_cannot_be_graded_as_missing(tmp_path: Path) -> None:
    view = observed(tmp_path, complete=True, events=[("tool.proposed", {"name": "x"})])
    (tmp_path / "payloads/000001.json").write_text("{}")
    with pytest.raises(ValueError, match="hash"):
        load_outcome(view.directory)


def test_non_json_payload_is_retained(tmp_path: Path) -> None:
    view = observed(tmp_path, complete=True, events=[("adapter.completed", "not json")])
    assert view.events[0]["payload"] == "not json"


# Reuse the engineering fixture, not a second environment authoring scheme.
from wattweave_energy_agent.evaluation.suite.execution import run_suite  # noqa: E402
from wattweave_energy_agent.evaluation.suite.models import SuiteConfig  # noqa: E402


def test_semantic_judge_retries_on_same_outcome_and_preserves_attempts(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    case = read_json(suite_inputs.dataset)[0]
    case["rubric"] = [
        {
            "criterionId": "continuity",
            "scope": {"turnId": "t2"},
            "pass": "保持备用目标",
            "fail": "忘记目标",
        }
    ]
    suite_inputs.dataset.write_text(__import__("json").dumps([case]))
    run = tmp_path / "run"
    run_suite(suite_inputs, run)
    attempts = []

    def judge(payload: dict[str, Any]) -> dict[str, Any]:
        attempts.append(payload)
        return (
            {"results": []}
            if len(attempts) % 2
            else {
                "results": [
                    {
                        "criterionId": "continuity",
                        "status": "PASS",
                        "reason": "目标延续",
                        "evidenceRefs": ["turns/t2"],
                    }
                ]
            }
        )

    graded = grade_run(run, tmp_path / "graded", judge=judge)
    assert len(attempts) == 4  # Two independent trials, no new Agent execution.
    assert all(t["response"] == "PASS" for t in graded["trials"])
    assert (tmp_path / "graded/reserve/trial-001/t2/attempt-001.json").exists()
    assert (tmp_path / "graded/reserve/trial-001/t2/error-001.json").exists()
    assert (tmp_path / "graded/reserve/trial-001/t2/attempt-002.json").exists()
    skipped = grade_run(run, tmp_path / "code-only")
    assert all(t["response"] == "INCOMPLETE" for t in skipped["trials"])


def test_legacy_adaptation_preserves_original_and_four_semantic_obligations() -> None:
    from wattweave_energy_agent.evaluation.suite.assets import ROOT
    from wattweave_energy_agent.evaluation.suite.legacy import adapt_case

    old = __import__("json").loads(
        (ROOT / "evals/home-energy-plant/positive-core/cases.v1.jsonl").read_text().splitlines()[0]
    )
    case = adapt_case(
        old,
        {"plantLocalNow": "2026-10-02T12:00:00+08:00"},
        environment_ref="env",
        evidence={"knowledge": "knowledge"},
    )
    assert case.turns[0].user_message == old["userQuery"]
    assert case.legacy is not None and case.legacy["case"] == old
    assert {
        "requiredClaimsMet",
        "forbiddenClaimsAvoided",
        "groundedInEvidence",
        "householdClarity",
    } <= {r.criterion_id for r in case.rubric}
    assert old["forbiddenClaims"][0] in next(
        r.pass_condition for r in case.rubric if r.criterion_id == "forbiddenClaimsAvoided"
    )


@pytest.mark.parametrize(
    "content",
    [
        '{"results": []}',
        '<think>provider analysis</think>\n{"results": []}',
        '<THINK>provider analysis</THINK>\n```json\n{"results": []}\n```',
        '```json\n{"results": []}\n```',
        '{"results": [], "reason": "literal <think>data</think>"}',
    ],
)
def test_live_judge_accepts_only_known_envelopes_and_preserves_raw_response(
    suite_inputs: SuiteConfig, monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI

    from wattweave_energy_agent.evaluation.suite.grading import make_judge

    monkeypatch.setenv("JUDGE_API_KEY", "test-key")
    suite_inputs.judge = suite_inputs.agent.model_copy()
    monkeypatch.setattr(
        ChatOpenAI, "invoke",
        lambda *args, **kwargs: AIMessage(
            content=content, response_metadata={"model_name": "test-judge"}
        ),
    )
    judge = make_judge(suite_inputs)
    value = judge({})
    assert value["results"] == []
    if "literal" in content:
        assert value["reason"] == "literal <think>data</think>"
    assert judge.last_response["content"] == content
    assert judge.actual_model == "test-judge"


@pytest.mark.parametrize(
    "content",
    [
        'explanation\n{"results": []}',
        '{"results": []}\ntrailing text',
        '<think>unclosed analysis\n{"results": []}',
        '<think>{"results": []}</think>',
        '[]',
    ],
)
def test_live_judge_rejects_ambiguous_or_incomplete_output_but_keeps_evidence(
    suite_inputs: SuiteConfig, monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI

    from wattweave_energy_agent.evaluation.suite.grading import make_judge

    monkeypatch.setenv("JUDGE_API_KEY", "test-key")
    suite_inputs.judge = suite_inputs.agent.model_copy()
    monkeypatch.setattr(ChatOpenAI, "invoke", lambda *args, **kwargs: AIMessage(content=content))
    judge = make_judge(suite_inputs)
    with pytest.raises(ValueError):
        judge({})
    assert judge.last_response["content"] == content


def test_real_judge_boundary_saves_invalid_and_valid_raw_attempts_without_agent_rerun(
    suite_inputs: SuiteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI

    case = read_json(suite_inputs.dataset)[0]
    case["rubric"] = [
        {"criterionId": "continuity", "scope": {"turnId": "t2"},
         "pass": "保持目标", "fail": "丢失目标"}
    ]
    suite_inputs.dataset.write_text(__import__("json").dumps([case]))
    suite_inputs.judge = suite_inputs.agent.model_copy()
    run = tmp_path / "run"
    run_suite(suite_inputs, run)
    original_receipts = {p: p.read_bytes() for p in run.rglob("outcome.receipt.json")}
    attempts = []
    verdict = (
        '<think>analysis</think>\n```json\n'
        '{"results": [{"criterionId": "continuity", "status": "PASS", '
        '"reason": "延续目标", "evidenceRefs": ["turns/t2"]}]}\n```'
    )

    def invoke(*args: Any, **kwargs: Any) -> AIMessage:
        content = "invalid JSON" if len(attempts) % 2 == 0 else verdict
        attempts.append(content)
        return AIMessage(content=content)

    monkeypatch.setenv("JUDGE_API_KEY", "test-key")
    monkeypatch.setattr(ChatOpenAI, "invoke", invoke)
    grading = tmp_path / "grading"
    graded = grade_run(run, grading, with_judge=True)
    assert all(t["response"] == "PASS" for t in graded["trials"])
    assert len(attempts) == 4
    assert all(p.read_bytes() == content for p, content in original_receipts.items())
    scope = grading / "reserve/trial-001/t2"
    assert read_json(scope / "error-001.json")["rawResponse"]["content"] == "invalid JSON"
    assert read_json(scope / "attempt-002.json")["rawResponse"]["content"] == verdict


def test_judge_gets_exact_reference_ids_and_retry_feedback_with_saved_inputs(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    import copy

    case = read_json(suite_inputs.dataset)[0]
    case["rubric"] = [
        {"criterionId": "continuity", "scope": {"turnId": "t2"},
         "pass": "保持目标", "fail": "丢失目标"}
    ]
    suite_inputs.dataset.write_text(__import__("json").dumps([case]))
    run = tmp_path / "run"
    run_suite(suite_inputs, run)
    inputs = []

    def judge(payload: dict[str, Any]) -> dict[str, Any]:
        inputs.append(copy.deepcopy(payload))
        refs = ["turns/t2.reply.text"] if len(inputs) % 2 else ["turns/t2"]
        return {"results": [{"criterionId": "continuity", "status": "PASS",
                             "reason": "延续目标", "evidenceRefs": refs}]}

    grading = tmp_path / "grading"
    graded = grade_run(run, grading, judge=judge)
    assert all(t["response"] == "PASS" for t in graded["trials"])
    assert len(inputs) == 4
    first, retry = inputs[:2]
    assert set(first["allowedEvidenceRefs"]) == set(first["evidence"])
    assert "turns/t2" in first["targetBehaviorRefs"]
    assert "turns/t1" not in first["targetBehaviorRefs"]
    assert "gold/authority" not in first["targetBehaviorRefs"]
    assert "retryFeedback" not in first
    assert retry["retryFeedback"] == "Invalid Judge evidence reference"
    assert retry["evidence"] == first["evidence"]
    scope = grading / "reserve/trial-001/t2"
    assert read_json(scope / "input.json") == first
    assert read_json(scope / "input-001.json") == first
    assert read_json(scope / "input-002.json") == retry
