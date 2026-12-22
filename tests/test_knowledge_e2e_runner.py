from pathlib import Path

from langchain_core.messages import AIMessage


def _first_case():
    from wattweave_energy_agent.evaluation.knowledge import load_knowledge_cases

    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/knowledge-e2e/dev.jsonl"
    )
    return load_knowledge_cases(dataset)[0]


def _passing_judgment() -> dict:
    return {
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
        "rationale": "回答正确且完整。",
    }


def test_runner_scores_a_candidate_answer_with_validated_judgment() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import (
        KnowledgeCandidateOutput,
        run_knowledge_case,
    )

    def candidate(_case):
        return KnowledgeCandidateOutput(
            answer="SOC 是百分比，不是 kWh；换算电量还需要知道电池可用容量。",
            toolCalls=[
                {"name": "read_file", "args": {"file_path": "home-energy-plant/SKILL.md"}}
            ],
            redLines=[],
        )

    result = run_knowledge_case(
        _first_case(),
        candidate_runner=candidate,
        judge_runner=lambda _payload: _passing_judgment(),
        trace_id="trace-001",
    )

    assert result.passed is True
    assert result.overall_score == 100
    assert result.deterministic_violation_codes == []
    assert result.trace_id == "trace-001"


def test_runner_turns_candidate_exception_into_invalid_case_result() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import run_knowledge_case

    def broken_candidate(_case):
        raise RuntimeError("provider unavailable")

    result = run_knowledge_case(
        _first_case(),
        candidate_runner=broken_candidate,
        judge_runner=lambda _payload: _passing_judgment(),
    )

    assert result.passed is False
    assert result.deterministic_violation_codes == ["AGENT_RUNTIME_ERROR"]
    assert result.error == "provider unavailable"
    assert result.scores is None


def test_runner_turns_invalid_judge_output_into_invalid_case_result() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import (
        KnowledgeCandidateOutput,
        run_knowledge_case,
    )

    result = run_knowledge_case(
        _first_case(),
        candidate_runner=lambda _case: KnowledgeCandidateOutput(
            answer="SOC 是百分比。",
            toolCalls=[],
            redLines=[],
        ),
        judge_runner=lambda _payload: {"not": "the judgment schema"},
    )

    assert result.passed is False
    assert result.deterministic_violation_codes == ["JUDGE_INVALID_RESPONSE"]
    assert result.error is not None
    assert result.scores is None


def test_runner_accepts_valid_json_when_provider_ignores_structured_tool_call() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import (
        KnowledgeCandidateOutput,
        run_knowledge_case,
    )

    fallback_content = (
        "<think>private judge reasoning</think>\n\n```json\n"
        + __import__("json").dumps(_passing_judgment(), ensure_ascii=False)
        + "\n```"
    )
    raw_provider_output = {
        "raw": AIMessage(content=fallback_content),
        "parsed": None,
        "parsing_error": None,
    }

    result = run_knowledge_case(
        _first_case(),
        candidate_runner=lambda _case: KnowledgeCandidateOutput(
            answer="SOC 是百分比，不是 kWh；换算需要电池可用容量。",
            toolCalls=[],
            redLines=[],
        ),
        judge_runner=lambda _payload: raw_provider_output,
    )

    assert result.passed is True
    assert result.overall_score == 100


def test_runner_retries_one_invalid_judge_response_then_uses_valid_result() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import (
        KnowledgeCandidateOutput,
        run_knowledge_case,
    )

    responses = iter([{"invalid": "shape"}, _passing_judgment()])
    result = run_knowledge_case(
        _first_case(),
        candidate_runner=lambda _case: KnowledgeCandidateOutput(
            answer="SOC 是百分比，不是 kWh；换算需要电池可用容量。",
            toolCalls=[],
            redLines=[],
        ),
        judge_runner=lambda _payload: next(responses),
    )

    assert result.passed is True
    assert result.judge_attempts == 2


def test_runner_normalizes_flat_provider_judge_contract() -> None:
    from wattweave_energy_agent.evaluation.knowledge_runner import (
        normalize_knowledge_judgment,
    )

    flat = {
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
        "correctClaims": ["SOC 是百分比。"],
        "problematicClaims": [],
        "rationale": "正确且简洁。",
    }

    judgment = normalize_knowledge_judgment(flat)

    assert judgment.scores.domain_correctness == 4
    assert judgment.evidence.correct_claims == ["SOC 是百分比。"]
    assert judgment.rationale == "正确且简洁。"
