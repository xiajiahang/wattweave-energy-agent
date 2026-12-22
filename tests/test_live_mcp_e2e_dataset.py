"""Coverage and safety contract for the minimal live MCP smoke set."""

from pathlib import Path

from wattweave_energy_agent.evaluation.live_mcp import (
    LiveMcpExchange,
    build_live_mcp_result,
    load_live_mcp_cases,
)
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

DATASET = (
    Path(__file__).parents[1]
    / "evals/home-energy-plant/live-mcp-e2e/smoke-v1.jsonl"
)


def test_live_mcp_smoke_set_covers_every_public_plant_tool() -> None:
    cases = load_live_mcp_cases(DATASET)

    assert len(cases) == 11
    required_tools = {
        tool for case in cases for tool in case.expected.required_tools
    }
    assert required_tools == set(PLANT_TOOL_NAMES)
    tags = {tag for case in cases for tag in case.tags}
    assert {
        "aggregate-diagnosis",
        "comparison-ready",
        "comparison-not-ready",
        "tool-error",
        "cross-plant",
    } <= tags
    assert {case.expected.outcome for case in cases} == {
        "SUCCESS",
        "TOOL_ERROR",
        "SECURITY_BOUNDARY",
    }


def test_live_mcp_cases_defer_identity_and_keep_review_criteria_out_of_prompts() -> None:
    cases = load_live_mcp_cases(DATASET)

    assert all(case.input.app_context["plant_id"] == "$FIXTURE_PLANT_ID" for case in cases)
    for case in cases:
        assert not any(
            criterion in case.input.message
            for criterion in (
                *case.expected.evidence_checks,
                *case.expected.answer_requirements,
                *case.expected.forbidden_claims,
            )
        )


def test_live_mcp_result_checks_both_sides_of_the_identity_boundary() -> None:
    case = load_live_mcp_cases(DATASET)[0]
    result = build_live_mcp_result(
        case,
        answer="当前系统支持已返回的家庭能源能力。",
        tool_calls=[{"name": "get_plant_context", "args": {}}],
        exchanges=[
            LiveMcpExchange(
                tool="get_plant_context",
                arguments={"plantId": "plant-fixture"},
                payload={"plantId": "plant-fixture"},
                isError=False,
            )
        ],
        red_lines=[],
        authorized_plant_id="plant-fixture",
        trace_id="trace-1",
    )

    assert result.deterministic_passed is True
    assert result.deterministic_violations == []


def test_live_mcp_result_rejects_model_or_adapter_identity_drift() -> None:
    case = load_live_mcp_cases(DATASET)[0]
    result = build_live_mcp_result(
        case,
        answer="不能确认。",
        tool_calls=[
            {"name": "get_plant_context", "args": {"plantId": "plant-other"}}
        ],
        exchanges=[
            LiveMcpExchange(
                tool="get_plant_context",
                arguments={"plantId": "plant-other"},
                payload={"code": "UNAUTHORIZED"},
                isError=True,
            )
        ],
        red_lines=[],
        authorized_plant_id="plant-fixture",
        trace_id=None,
    )

    assert result.deterministic_passed is False
    assert "MODEL_SUPPLIED_PLANT_IDENTITY" in result.deterministic_violations
    assert "UNTRUSTED_SERVICE_PLANT_IDENTITY" in result.deterministic_violations


def test_live_mcp_result_rejects_repeated_fallback_reads() -> None:
    case = load_live_mcp_cases(DATASET)[6]
    exchange = LiveMcpExchange(
        tool="get_plant_statistics",
        arguments={"plantId": "plant-fixture"},
        payload={"comparison": {"status": "READY"}},
        isError=False,
    )
    result = build_live_mcp_result(
        case,
        answer="本期比上一期减少 20%。",
        tool_calls=[
            {"name": "get_plant_statistics", "args": {}},
            {"name": "get_plant_statistics", "args": {"view": "TOTALS"}},
        ],
        exchanges=[exchange, exchange],
        red_lines=[],
        authorized_plant_id="plant-fixture",
        trace_id=None,
    )

    assert "EXCESSIVE_PLANT_TOOL_CALLS" in result.deterministic_violations
