from __future__ import annotations

import json
from pathlib import Path

from wattweave_energy_agent.evaluation.diagnosis import (
    build_diagnosis_result,
    load_diagnosis_cases,
)
from wattweave_energy_agent.evaluation.live_mcp import LiveMcpExchange


def _case_payload() -> dict[str, object]:
    return {
        "schemaVersion": "1.0.0",
        "caseId": "diagnosis-e2e-001",
        "scenario": "diagnostics/ess-not-charging--soc-upper-limit-reached.yaml",
        "input": {
            "message": "为什么电池现在没有充电？",
            "appContext": {
                "plant_id": "$FIXTURE_PLANT_ID",
                "user_id": "diagnosis_eval",
                "timezone": "Asia/Shanghai",
                "now": "2026-09-08T19:30:00+08:00",
            },
        },
        "expected": {
            "diagnosticType": "ESS_NOT_CHARGING",
            "outcomeCode": "SOC_UPPER_LIMIT_REACHED",
            "requiredFindingCodes": [
                "ESS_NOT_CHARGING_OBSERVED",
                "SOC_UPPER_LIMIT_BINDING",
            ],
            "requiredMissingCodes": [],
            "answerRequirements": ["说明充电截止 SOC 已达到"],
            "forbiddenClaims": ["声称设备故障"],
        },
        "tags": ["ess", "confirmed"],
    }


def test_load_diagnosis_cases_accepts_strict_versioned_jsonl(tmp_path: Path) -> None:
    dataset = tmp_path / "cases.jsonl"
    dataset.write_text(json.dumps(_case_payload()) + "\n", encoding="utf-8")

    cases = load_diagnosis_cases(dataset)

    assert [case.case_id for case in cases] == ["diagnosis-e2e-001"]
    assert cases[0].expected.diagnostic_type == "ESS_NOT_CHARGING"


def test_build_diagnosis_result_accepts_one_context_bound_aggregate_call(
    tmp_path: Path,
) -> None:
    case_file = tmp_path / "case.jsonl"
    case = load_diagnosis_cases_from_payload(_case_payload(), case_file)
    payload = {
        "diagnosticType": "ESS_NOT_CHARGING",
        "time": {
            "target": {
                "kind": "OBSERVATION",
                "observedAt": "2026-09-08T19:30:00+08:00",
            }
        },
        "outcome": {
            "code": "SOC_UPPER_LIMIT_REACHED",
            "certainty": "CONFIRMED",
            "normality": "NORMAL",
            "recommendedActionCode": "MONITOR_OPERATION",
        },
        "findings": [
            {"code": "ESS_NOT_CHARGING_OBSERVED", "values": {}},
            {"code": "SOC_UPPER_LIMIT_BINDING", "values": {"socPercent": 90}},
        ],
        "missing": [],
    }

    result = build_diagnosis_result(
        case,
        answer="当前 SOC 已达到 90% 的充电截止值，因此系统停止充电。",
        tool_calls=[
            {
                "name": "diagnose_plant_behavior",
                "args": {
                    "diagnosticType": "ESS_NOT_CHARGING",
                    "time": payload["time"],
                },
            }
        ],
        exchanges=[
            LiveMcpExchange(
                tool="diagnose_plant_behavior",
                arguments={
                    "plantId": "plant-fixture",
                    "diagnosticType": "ESS_NOT_CHARGING",
                    "time": payload["time"],
                },
                payload=payload,
                isError=False,
            )
        ],
        authorized_plant_id="plant-fixture",
        trace_id="trace-1",
    )

    assert result.deterministic_passed
    assert result.deterministic_violations == []


def test_build_diagnosis_result_rejects_primitive_reconstruction(
    tmp_path: Path,
) -> None:
    case_file = tmp_path / "case.jsonl"
    case = load_diagnosis_cases_from_payload(_case_payload(), case_file)

    result = build_diagnosis_result(
        case,
        answer="无法判断。",
        tool_calls=[
            {"name": "diagnose_plant_behavior", "args": {"diagnosticType": "ESS_NOT_CHARGING"}},
            {"name": "get_plant_snapshot", "args": {}},
        ],
        exchanges=[],
        authorized_plant_id="plant-fixture",
        trace_id=None,
    )

    assert not result.deterministic_passed
    assert "PRIMITIVE_DIAGNOSIS_RECONSTRUCTION" in result.deterministic_violations


def load_diagnosis_cases_from_payload(
    payload: dict[str, object], path: Path
):
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    try:
        return load_diagnosis_cases(path)[0]
    finally:
        path.unlink(missing_ok=True)
