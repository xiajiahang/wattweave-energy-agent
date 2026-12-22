"""Tool-core semantic scoring must never turn missing evidence into a pass."""

import pytest

from wattweave_energy_agent.evaluation.tool_core_judge import (
    ToolCoreJudgment,
    build_judge_payload,
    invoke_judge_with_retries,
    score_tool_core_case,
)


def test_knowledge_judge_uses_domain_evidence_without_plant_calls() -> None:
    case = {"caseId": "core-0001", "userQuery": "计划一定执行吗？",
            "requiredClaims": ["不一定"], "forbiddenClaims": ["保证执行"],
            "evidenceMode": "KNOWLEDGE", "knowledgeSources": ["domain.md"]}
    candidate = {"caseId": "core-0001", "userQuery": case["userQuery"],
                 "answer": "不一定。", "modelToolCalls": []}
    evidence = {"caseId": "core-0001", "passed": True, "responses": [],
                "knowledgeEvidence": [{"path": "domain.md", "content": "计划不是行为保证"}]}
    payload = build_judge_payload(case, candidate, evidence)
    assert payload["knowledgeEvidence"] == evidence["knowledgeEvidence"]
    assert payload["independentToolEvidence"] == []
    evidence["knowledgeEvidence"] = []
    with pytest.raises(ValueError, match="knowledge evidence"):
        build_judge_payload(case, candidate, evidence)


def test_judge_payload_uses_independent_tool_evidence() -> None:
    case = {
        "caseId": "tool-core-s01",
        "userQuery": "我家光伏装了多大？",
        "requiredClaims": ["给出装机容量。"],
        "forbiddenClaims": ["把容量说成当前功率。"],
    }
    candidate = {
        "caseId": "tool-core-s01",
        "userQuery": case["userQuery"],
        "answer": "光伏装机 6 kW。",
        "modelToolCalls": [{"name": "get_plant_context", "args": {}}],
        "flowPassed": True,
    }
    evidence = {
        "caseId": "tool-core-s01",
        "passed": True,
        "responses": [{"tool": "get_plant_context", "output": {"pvCapacityKw": 6}}],
    }
    payload = build_judge_payload(case, candidate, evidence)

    assert payload["userQuery"] == "我家光伏装了多大？"
    assert payload["independentToolEvidence"] == evidence["responses"]
    assert payload["candidateAnswer"] == "光伏装机 6 kW。"


def test_judge_payload_rejects_wrong_or_failed_fixture() -> None:
    case = {
        "caseId": "tool-core-s01",
        "userQuery": "?",
        "requiredClaims": [],
        "forbiddenClaims": [],
    }
    candidate = {"caseId": "tool-core-s01", "answer": "x", "modelToolCalls": []}
    with pytest.raises(ValueError, match="case id mismatch"):
        build_judge_payload(case, candidate, {"caseId": "tool-core-s02", "passed": True})
    with pytest.raises(ValueError, match="independent evidence"):
        build_judge_payload(case, candidate, {"caseId": "tool-core-s01", "passed": False})


def test_semantic_pass_requires_all_dimensions_and_flow() -> None:
    judgment = ToolCoreJudgment(
        requiredClaimsMet=True,
        forbiddenClaimsAvoided=True,
        groundedInEvidence=True,
        householdClarity=True,
        issues=[],
        rationale="已回答并有证据。",
    )
    assert score_tool_core_case(judgment, flow_passed=True) is True
    assert score_tool_core_case(judgment, flow_passed=False) is False
    assert score_tool_core_case(
        judgment.model_copy(update={"grounded_in_evidence": False}), flow_passed=True
    ) is False


def test_invalid_judge_response_is_retried_before_scoring() -> None:
    attempts = iter(
        [
            {"parsed": None, "parsing_error": ValueError("invalid JSON")},
            {"parsed": ToolCoreJudgment(
                requiredClaimsMet=True,
                forbiddenClaimsAvoided=True,
                groundedInEvidence=True,
                householdClarity=True,
                issues=[],
                rationale="有依据。",
            )},
        ]
    )
    judgment, count = invoke_judge_with_retries(lambda: next(attempts))
    assert count == 2
    assert judgment.required_claims_met


def test_persistently_invalid_judge_response_is_not_a_pass() -> None:
    with pytest.raises(ValueError, match="invalid structured output"):
        invoke_judge_with_retries(lambda: {"parsed": None}, max_attempts=2)


def _history_inputs() -> tuple[dict, dict, dict]:
    case = {"caseId": "s07", "userQuery": "昨晚电量怎么变的？",
            "requiredClaims": ["说明范围和变化。"], "forbiddenClaims": []}
    arguments = {"start": "2026-09-24T18:00:00+08:00",
                 "end": "2026-09-25T06:00:00+08:00", "signals": ["batterySoc"]}
    candidate = {"caseId": "s07", "answer": "18:00 至 06:00 电量上升。",
                 "userQuery": case["userQuery"],
                 "modelToolCalls": [{"name": "get_plant_timeseries", "args": arguments}]}
    evidence = {"caseId": "s07", "passed": True, "responses": [{
        "tool": "get_plant_timeseries", "arguments": dict(arguments),
        "output": {"summary": {"batterySoc": {"changePercentagePoints": 6}}},
    }]}
    return case, candidate, evidence


def test_different_audit_window_cannot_judge_candidate_facts() -> None:
    case, candidate, evidence = _history_inputs()
    evidence["responses"][0]["arguments"]["start"] = "2026-09-24T22:00:00+08:00"
    with pytest.raises(ValueError, match="matching independent evidence"):
        build_judge_payload(case, candidate, evidence)


def test_judge_accepts_equivalent_instants_and_excludes_unrelated_probes() -> None:
    case, candidate, evidence = _history_inputs()
    evidence["responses"][0]["arguments"]["start"] = "2026-09-24T10:00:00+00:00"
    evidence["responses"].append({"tool": "get_plant_snapshot", "arguments": {},
                                  "output": {"unrelated": True}})
    payload = build_judge_payload(case, candidate, evidence)
    assert len(payload["independentToolEvidence"]) == 1
    assert payload["independentToolEvidence"][0]["tool"] == "get_plant_timeseries"


def test_revised_question_cannot_reuse_old_answer() -> None:
    case, candidate, evidence = _history_inputs()
    candidate["userQuery"] = "昨天哪个时段用电量最多？"
    with pytest.raises(ValueError, match="question changed"):
        build_judge_payload(case, candidate, evidence)


def test_changed_tool_result_between_run_and_audit_is_invalid() -> None:
    case, candidate, evidence = _history_inputs()
    candidate["mcpCalls"] = [{"tool": "get_plant_timeseries", "isError": False,
                              "arguments": candidate["modelToolCalls"][0]["args"],
                              "output": {"summary": {"batterySoc": {"changePercentagePoints": 9}}}}]
    with pytest.raises(ValueError, match="changed between run and audit"):
        build_judge_payload(case, candidate, evidence)


def test_reproduced_request_error_is_behavioral_evidence_not_audit_failure():
    case, candidate, evidence = _history_inputs()
    response = evidence["responses"][0]
    response.update(isError=True, output={"error": "invalid signal"})
    candidate["mcpCalls"] = [dict(response)]
    payload = build_judge_payload(case, candidate, evidence)
    assert payload["independentToolEvidence"][0]["isError"] is True
    candidate["mcpCalls"][0]["isError"] = False
    with pytest.raises(ValueError, match="changed between run and audit"):
        build_judge_payload(case, candidate, evidence)
    candidate["mcpCalls"] = []
    with pytest.raises(ValueError, match="unconfirmed request error"):
        build_judge_payload(case, candidate, evidence)


def test_adapter_rejection_requires_matching_visible_tool_observation():
    case, candidate, evidence = _history_inputs()
    response = evidence["responses"][0]
    response.update(source="ADAPTER", isError=True,
                    output={"code": "INVALID_ARGUMENT", "message": "bad", "retryable": False})
    candidate["toolObservations"] = [dict(response)]
    assert build_judge_payload(case, candidate, evidence)["independentToolEvidence"] == [response]
    candidate["toolObservations"][0]["output"] = {"code": "different"}
    with pytest.raises(ValueError, match="changed between run and audit"):
        build_judge_payload(case, candidate, evidence)
    candidate["toolObservations"] = []
    with pytest.raises(ValueError, match="unconfirmed request error"):
        build_judge_payload(case, candidate, evidence)
