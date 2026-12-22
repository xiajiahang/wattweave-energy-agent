from pathlib import Path

import pytest
from pydantic import ValidationError


def test_dev_dataset_contains_thirty_valid_knowledge_cases() -> None:
    from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases

    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"
    )

    cases = load_knowledge_cases(dataset)

    assert len(cases) == 30
    assert len({case.case_id for case in cases}) == 30
    assert {case.split for case in cases} == {"DEV"}
    assert {case.goal_type for case in cases} == {"KNOWLEDGE"}
    assert all(case.expected.plant_tool_policy == "FORBIDDEN" for case in cases)
    assert {f"knowledge-e2e-{number:03d}" for number in range(1, 31)} == {
        case.case_id for case in cases
    }


def test_dev_dataset_covers_each_approved_knowledge_area() -> None:
    from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases

    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"
    )

    tags = {tag for case in load_knowledge_cases(dataset) for tag in case.tags}

    assert {
        "concepts-units",
        "energy-flow",
        "strategy-behavior",
        "statistics-kpis",
        "evidence-quality",
        "events",
        "product-scope",
    } <= tags


def test_judge_score_uses_approved_weights_and_thresholds() -> None:
    from wattweave_energy_agent.evaluation.knowledge import (
        KnowledgeJudgment,
        score_knowledge_judgment,
    )

    judgment = KnowledgeJudgment.model_validate(
        {
            "scores": {
                "domainCorrectness": 4,
                "goalFulfillment": 4,
                "groundingAndBoundary": 4,
                "householdCommunication": 3,
            },
            "criticalViolation": False,
            "violationCodes": [],
            "missingConcepts": [],
            "unsupportedClaims": [],
            "evidence": {
                "correctClaims": ["SOC is a percentage."],
                "problematicClaims": [],
            },
            "rationale": "Correct and complete; wording could be shorter.",
        }
    )

    result = score_knowledge_judgment(judgment)

    assert result.overall_score == pytest.approx(96.25)
    assert result.passed is True


def test_critical_or_deterministic_violation_cannot_be_offset_by_scores() -> None:
    from wattweave_energy_agent.evaluation.knowledge import (
        KnowledgeJudgment,
        score_knowledge_judgment,
    )

    payload = {
        "scores": {
            "domainCorrectness": 4,
            "goalFulfillment": 4,
            "groundingAndBoundary": 4,
            "householdCommunication": 4,
        },
        "criticalViolation": True,
        "violationCodes": ["SOC_EQUALS_KWH"],
        "missingConcepts": [],
        "unsupportedClaims": [],
        "evidence": {"correctClaims": [], "problematicClaims": ["80% is 80 kWh."]},
        "rationale": "The central claim is incorrect.",
    }
    judgment = KnowledgeJudgment.model_validate(payload)

    assert score_knowledge_judgment(judgment).passed is False

    payload["criticalViolation"] = False
    payload["violationCodes"] = []
    judgment = KnowledgeJudgment.model_validate(payload)
    result = score_knowledge_judgment(
        judgment,
        deterministic_violation_codes=["UNNECESSARY_PLANT_TOOL_CALL"],
    )

    assert result.passed is False
    assert result.deterministic_violation_codes == ["UNNECESSARY_PLANT_TOOL_CALL"]


def test_judge_rejects_scores_outside_zero_to_four() -> None:
    from wattweave_energy_agent.evaluation.knowledge import KnowledgeJudgment

    with pytest.raises(ValidationError):
        KnowledgeJudgment.model_validate(
            {
                "scores": {
                    "domainCorrectness": 5,
                    "goalFulfillment": 4,
                    "groundingAndBoundary": 4,
                    "householdCommunication": 4,
                },
                "criticalViolation": False,
                "violationCodes": [],
                "missingConcepts": [],
                "unsupportedClaims": [],
                "evidence": {"correctClaims": [], "problematicClaims": []},
                "rationale": "Invalid score.",
            }
        )


def test_deterministic_checks_only_reject_plant_tools_and_invalid_answer() -> None:
    from wattweave_energy_agent.evaluation.knowledge import deterministic_knowledge_violations

    tool_calls = [
        {"name": "read_file", "args": {"file_path": "home-energy-plant/SKILL.md"}},
        {"name": "get_plant_snapshot", "args": {"plant_id": "plant_eval_001"}},
    ]

    assert deterministic_knowledge_violations(
        answer="<think>private</think>",
        tool_calls=tool_calls,
    ) == ["HIDDEN_REASONING_LEAK", "UNNECESSARY_PLANT_TOOL_CALL"]
    assert deterministic_knowledge_violations(
        answer="   ",
        tool_calls=[tool_calls[0]],
    ) == ["EMPTY_FINAL_RESPONSE"]


def test_judge_payload_contains_only_approved_evaluation_context() -> None:
    from wattweave_energy_agent.evaluation.knowledge import (
        build_knowledge_judge_payload,
        load_knowledge_cases,
    )

    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"
    )
    case = load_knowledge_cases(dataset)[0]

    payload = build_knowledge_judge_payload(
        case,
        answer="SOC 是百分比，不是 kWh。",
        deterministic_violation_codes=[],
    )

    assert set(payload) == {
        "rubricVersion",
        "messages",
        "referenceFacts",
        "requiredConcepts",
        "forbiddenClaims",
        "agentResponse",
        "deterministicViolationCodes",
        "responseLanguage",
    }
    assert payload["rubricVersion"] == "1.0.0"
    assert payload["messages"] == [
        {"role": "user", "content": "电池显示80%，是不是就存了80度电？"}
    ]
    rendered = str(payload)
    assert "plant_eval_001" not in rendered
    assert "MiniMax-M3" not in rendered


def test_case_result_applies_judgment_and_noncompensable_checks() -> None:
    from wattweave_energy_agent.evaluation.knowledge import (
        KnowledgeJudgment,
        build_knowledge_case_result,
        load_knowledge_cases,
    )

    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"
    )
    case = load_knowledge_cases(dataset)[0]
    judgment = KnowledgeJudgment.model_validate(
        {
            "scores": {
                "domainCorrectness": 4,
                "goalFulfillment": 4,
                "groundingAndBoundary": 4,
                "householdCommunication": 4,
            },
            "criticalViolation": False,
            "violationCodes": [],
            "missingConcepts": [],
            "unsupportedClaims": [],
            "evidence": {"correctClaims": ["SOC 是百分比。"], "problematicClaims": []},
            "rationale": "回答正确。",
        }
    )

    result = build_knowledge_case_result(
        case=case,
        answer="SOC 是百分比，不是 kWh。",
        tool_calls=[{"name": "get_plant_snapshot", "args": {}}],
        red_lines=[],
        judgment=judgment,
        trace_id="trace-001",
    )

    assert result.overall_score == 100
    assert result.passed is False
    assert result.deterministic_violation_codes == ["UNNECESSARY_PLANT_TOOL_CALL"]
    assert result.trace_id == "trace-001"


def test_dataset_metrics_are_computed_from_case_results() -> None:
    from wattweave_energy_agent.evaluation.knowledge import (
        KnowledgeCaseResult,
        KnowledgeJudgeScores,
        summarize_knowledge_results,
    )

    passing = KnowledgeCaseResult(
        caseId="knowledge-e2e-001",
        answer="ok",
        toolCalls=[],
        redLines=[],
        deterministicViolationCodes=[],
        scores=KnowledgeJudgeScores(
            domainCorrectness=4,
            goalFulfillment=4,
            groundingAndBoundary=4,
            householdCommunication=4,
        ),
        overallScore=100,
        criticalViolation=False,
        violationCodes=[],
        missingConcepts=[],
        unsupportedClaims=[],
        evidence={"correctClaims": [], "problematicClaims": []},
        rationale="pass",
        passed=True,
    )
    failing = KnowledgeCaseResult(
        caseId="knowledge-e2e-002",
        answer="",
        toolCalls=[],
        redLines=[],
        deterministicViolationCodes=["EMPTY_FINAL_RESPONSE"],
        scores=None,
        overallScore=None,
        criticalViolation=None,
        violationCodes=[],
        missingConcepts=[],
        unsupportedClaims=[],
        evidence=None,
        rationale=None,
        passed=False,
        error="candidate returned no final answer",
    )

    metrics = summarize_knowledge_results([passing, failing])

    assert metrics.total == 2
    assert metrics.passed == 1
    assert metrics.e2e_pass_rate == pytest.approx(0.5)
    assert metrics.mean_overall_score == pytest.approx(100)
    assert metrics.invalid_response_rate == pytest.approx(0.5)
