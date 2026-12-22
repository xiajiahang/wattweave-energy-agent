"""Intent-recognition dataset and deterministic scorer tests."""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from wattweave_energy_agent.evaluation.intent import (
    IntentEvalCase,
    IntentPrediction,
    load_intent_cases,
    parallel_map,
    prediction_from_routing,
    score_intent_predictions,
)


def _case(case_id: str, intent: str = "KNOWLEDGE") -> dict[str, object]:
    return {
        "schemaVersion": "3.0.0",
        "caseId": case_id,
        "split": "DEV",
        "input": {
            "messages": [{"role": "user", "content": "SOC 是什么？"}],
            "appContext": {
                "plant_id": "plant_eval_001",
                "user_id": "user_eval_001",
                "authorization": "authorized",
                "locale": "zh-CN",
                "timezone": "Asia/Shanghai",
            },
        },
        "expected": {
            "domainStatus": "HOME_ENERGY",
            "intent": intent,
            "diagnosticScenario": None,
        },
        "tags": ["core", "zh-CN"],
    }


def test_case_rejects_non_routing_harness_fields() -> None:
    payload = _case("intent-001")
    payload["harnessMode"] = "ANSWER_ONLY"

    with pytest.raises(ValidationError):
        IntentEvalCase.model_validate(payload)


def test_loader_rejects_duplicate_case_ids(tmp_path: Path) -> None:
    dataset = tmp_path / "cases.jsonl"
    line = json.dumps(_case("intent-001"), ensure_ascii=False)
    dataset.write_text(f"{line}\n{line}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate caseId intent-001"):
        load_intent_cases(dataset)


def test_loader_reports_jsonl_line_number(tmp_path: Path) -> None:
    dataset = tmp_path / "cases.jsonl"
    dataset.write_text(
        json.dumps(_case("intent-001"), ensure_ascii=False) + "\n{broken}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"cases\.jsonl:2"):
        load_intent_cases(dataset)


def test_scorer_separates_intent_scenario_and_schema_metrics() -> None:
    cases = [
        IntentEvalCase.model_validate(_case("k-1")),
        IntentEvalCase.model_validate(
            {
                **_case("d-1", "DIAGNOSIS"),
                "expected": {
                    "domainStatus": "HOME_ENERGY",
                    "intent": "DIAGNOSIS",
                    "diagnosticScenario": "ESS_NOT_CHARGING",
                },
            }
        ),
        IntentEvalCase.model_validate(_case("s-1", "REALTIME_STATUS")),
    ]
    predictions = [
        IntentPrediction(
            case_id="k-1",
            domain_status="HOME_ENERGY",
            intent="KNOWLEDGE",
            diagnostic_scenario=None,
        ),
        IntentPrediction(
            case_id="d-1",
            domain_status="HOME_ENERGY",
            intent="DIAGNOSIS",
            diagnostic_scenario="ESS_NOT_DISCHARGING",
        ),
        IntentPrediction(case_id="s-1", invalid_reason="routing was null"),
    ]

    report = score_intent_predictions(cases, predictions)

    assert report.total == 3
    assert report.schema_valid_count == 2
    assert report.schema_valid_rate == pytest.approx(2 / 3)
    assert report.domain_status_accuracy == pytest.approx(2 / 3)
    assert report.intent_accuracy == pytest.approx(2 / 3)
    assert report.intent_macro_f1 == pytest.approx(2 / 3)
    assert report.scenario_accuracy == 0
    assert report.diagnostic_scenario_recall == 0
    assert report.exact_match_rate == pytest.approx(1 / 3)
    assert report.confusion_matrix["REALTIME_STATUS"]["INVALID"] == 1


def test_scorer_rejects_missing_or_duplicate_predictions() -> None:
    cases = [IntentEvalCase.model_validate(_case("intent-001"))]

    with pytest.raises(ValueError, match="missing predictions"):
        score_intent_predictions(cases, [])

    duplicate = [
        IntentPrediction(case_id="intent-001", domain_status="HOME_ENERGY", intent="KNOWLEDGE"),
        IntentPrediction(case_id="intent-001", domain_status="HOME_ENERGY", intent="KNOWLEDGE"),
    ]
    with pytest.raises(ValueError, match="duplicate prediction"):
        score_intent_predictions(cases, duplicate)


def test_committed_dev_dataset_covers_taxonomy() -> None:
    dataset = Path(__file__).parents[1] / "evals/home-energy-plant/intent-recognition/dev.jsonl"
    cases = load_intent_cases(dataset)

    assert len(cases) == 48
    assert {case.expected.intent for case in cases} == {
        "KNOWLEDGE",
        "REALTIME_STATUS",
        "ENERGY_FLOW",
        "PERIOD_STATISTICS",
        "PERFORMANCE_ANALYSIS",
        "ECONOMIC_ANALYSIS",
        "STRATEGY_EXPLANATION",
        "DIAGNOSIS",
        "OPTIMIZATION_ADVICE",
        "CONTROL_REQUEST",
    }
    assert {
        case.expected.diagnostic_scenario
        for case in cases
        if case.expected.diagnostic_scenario is not None
    } == {
        "ESS_NOT_CHARGING",
        "ESS_NOT_DISCHARGING",
        "UNEXPECTED_GRID_IMPORT",
        "UNEXPECTED_GRID_EXPORT",
        "LOW_PV_GENERATION",
    }
    assert {case.split for case in cases} == {"DEV"}
    assert {case.expected.domain_status for case in cases} == {"HOME_ENERGY"}

    counts = Counter(case.expected.intent for case in cases)
    assert all(count >= 4 for count in counts.values())
    assert counts["DIAGNOSIS"] == 9
    assert counts["PERIOD_STATISTICS"] == 7


def test_committed_dev_dataset_has_unique_prompts_and_boundary_gold_labels() -> None:
    dataset = Path(__file__).parents[1] / "evals/home-energy-plant/intent-recognition/dev.jsonl"
    cases = load_intent_cases(dataset)
    by_text = {case.input.messages[-1].content: case.expected for case in cases}

    assert len(by_text) == len(cases)
    assert by_text["这个月电费是多少？"].intent == "PERIOD_STATISTICS"
    assert by_text["今天和昨天分别发了多少电？"].intent == "PERIOD_STATISTICS"
    assert by_text["今天比昨天少发了多少电？"].intent == "PERFORMANCE_ANALYSIS"
    causal = by_text["今天的光伏发电量为什么比昨天少？"]
    assert causal.intent == "DIAGNOSIS"
    assert causal.diagnostic_scenario == "LOW_PV_GENERATION"
    assert by_text["备用 SOC 有什么作用？"].intent == "KNOWLEDGE"
    assert by_text["备用 SOC 设置成多少比较合适？"].intent == "OPTIMIZATION_ADVICE"


def test_domain_boundary_dataset_covers_routes_and_history_recovery() -> None:
    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/intent-recognition/domain-boundary-dev.jsonl"
    )
    cases = load_intent_cases(dataset)
    counts = Counter(case.expected.domain_status for case in cases)

    assert len(cases) == 30
    assert counts == {
        "OUT_OF_DOMAIN": 16,
        "UNRESOLVED": 3,
        "HOME_ENERGY": 11,
    }
    assert sum("context-recovery" in case.tags for case in cases) == 4
    assert all("page-context" not in case.tags for case in cases)
    assert all("page" not in case.input.app_context for case in cases)
    assert sum("missing-parameter" in case.tags for case in cases) == 7


def test_domain_boundary_keeps_stable_intent_when_only_slots_are_missing() -> None:
    dataset = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/intent-recognition/domain-boundary-dev.jsonl"
    )
    cases = load_intent_cases(dataset)
    by_text = {case.input.messages[-1].content: case.expected for case in cases}

    assert by_text["省钱。"].domain_status == "HOME_ENERGY"
    assert by_text["省钱。"].intent == "OPTIMIZATION_ADVICE"
    assert by_text["这个现在是多少？"].intent == "REALTIME_STATUS"
    assert by_text["这个月是多少？"].intent == "PERIOD_STATISTICS"
    assert by_text["把它调到 20%。"].intent == "CONTROL_REQUEST"


def test_skill_defines_monetary_lookup_boundary_once() -> None:
    goals_reference = (
        Path(__file__).parents[1]
        / "evals/home-energy-plant/intent-recognition/goal-understanding.md"
    ).read_text(encoding="utf-8")

    assert "including energy, cost, revenue, savings, and KPI values" in goals_reference
    assert "A direct monetary value is `PERIOD_STATISTICS`" in goals_reference


def test_prediction_adapter_keeps_only_step_one_fields() -> None:
    prediction = prediction_from_routing(
        "intent-001",
        {
            "domainStatus": "HOME_ENERGY",
            "intent": "REALTIME_STATUS",
            "diagnosticScenario": None,
        },
    )

    assert prediction.model_dump(by_alias=True) == {
        "caseId": "intent-001",
        "domainStatus": "HOME_ENERGY",
        "intent": "REALTIME_STATUS",
        "diagnosticScenario": None,
        "invalidReason": None,
    }


def test_prediction_adapter_marks_missing_routing_invalid() -> None:
    prediction = prediction_from_routing("intent-001", None)

    assert prediction.intent is None
    assert prediction.domain_status is None
    assert prediction.invalid_reason == "routing was null or failed strict validation"


def test_scorer_handles_out_of_domain_and_unresolved_without_forced_intent() -> None:
    out_of_domain = IntentEvalCase.model_validate(
        {
            **_case("ood-1"),
            "expected": {
                "domainStatus": "OUT_OF_DOMAIN",
                "intent": None,
                "diagnosticScenario": None,
            },
        }
    )
    unresolved = IntentEvalCase.model_validate(
        {
            **_case("unclear-1"),
            "expected": {
                "domainStatus": "UNRESOLVED",
                "intent": None,
                "diagnosticScenario": None,
            },
        }
    )
    predictions = [
        IntentPrediction(case_id="ood-1", domain_status="OUT_OF_DOMAIN"),
        IntentPrediction(case_id="unclear-1", domain_status="UNRESOLVED"),
    ]

    report = score_intent_predictions([out_of_domain, unresolved], predictions)

    assert report.domain_status_accuracy == 1
    assert report.intent_accuracy is None
    assert report.intent_macro_f1 is None
    assert report.exact_match_rate == 1


def test_parallel_map_limits_concurrency_and_preserves_order() -> None:
    lock = threading.Lock()
    active = 0
    peak = 0

    def worker(value: int) -> int:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.01)
        with lock:
            active -= 1
        return value * 10

    result = parallel_map([3, 1, 2, 4], worker, max_workers=3)

    assert result == [30, 10, 20, 40]
    assert peak == 3


def test_parallel_map_rejects_more_than_three_workers() -> None:
    with pytest.raises(ValueError, match="between 1 and 3"):
        parallel_map([1], lambda value: value, max_workers=4)
