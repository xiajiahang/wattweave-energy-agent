"""Step-1 intent-recognition dataset contract and deterministic scoring."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wattweave_energy_agent.routing import (
    DiagnosticScenario,
    DomainStatus,
    Intent,
    RoutingDecision,
)

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class EvalMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class IntentEvalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[EvalMessage] = Field(min_length=1)
    app_context: dict[str, object] = Field(alias="appContext")

    @model_validator(mode="after")
    def last_message_is_user(self) -> IntentEvalInput:
        if self.messages[-1].role != "user":
            raise ValueError("the final evaluation message must be from the user")
        return self


class ExpectedIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    domain_status: DomainStatus = Field(alias="domainStatus")
    intent: Intent | None
    diagnostic_scenario: DiagnosticScenario | None = Field(alias="diagnosticScenario")

    @model_validator(mode="after")
    def scenario_matches_intent(self) -> ExpectedIntent:
        if self.domain_status == "HOME_ENERGY" and self.intent is None:
            raise ValueError("HOME_ENERGY requires intent")
        if self.domain_status != "HOME_ENERGY" and self.intent is not None:
            raise ValueError("non-HOME_ENERGY outcomes require null intent")
        if self.domain_status != "HOME_ENERGY" and self.diagnostic_scenario is not None:
            raise ValueError("non-HOME_ENERGY outcomes require null diagnosticScenario")
        if self.diagnostic_scenario is not None and self.intent != "DIAGNOSIS":
            raise ValueError("diagnosticScenario is only valid for DIAGNOSIS")
        return self


class IntentEvalCase(BaseModel):
    """One immutable Step-1 intent-recognition example."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["3.0.0"] = Field(alias="schemaVersion")
    case_id: str = Field(alias="caseId", pattern=r"^[a-z0-9][a-z0-9-]*$")
    split: Literal["DEV", "RELEASE", "CHALLENGE", "PRODUCTION_REGRESSION"]
    input: IntentEvalInput
    expected: ExpectedIntent
    tags: list[str] = Field(default_factory=list)


class IntentPrediction(BaseModel):
    """A model result normalized for the Step-1 scorer."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(alias="caseId")
    domain_status: DomainStatus | None = Field(default=None, alias="domainStatus")
    intent: Intent | None = None
    diagnostic_scenario: DiagnosticScenario | None = Field(default=None, alias="diagnosticScenario")
    invalid_reason: str | None = Field(default=None, alias="invalidReason")

    @model_validator(mode="after")
    def valid_or_invalid(self) -> IntentPrediction:
        if self.invalid_reason is None and self.domain_status is None:
            raise ValueError("a valid prediction requires domainStatus")
        if self.invalid_reason is not None and (
            self.domain_status is not None
            or self.intent is not None
            or self.diagnostic_scenario is not None
        ):
            raise ValueError("an invalid prediction cannot contain classified fields")
        if self.domain_status == "HOME_ENERGY" and self.intent is None:
            raise ValueError("HOME_ENERGY requires intent")
        if self.domain_status not in {None, "HOME_ENERGY"} and self.intent is not None:
            raise ValueError("non-HOME_ENERGY outcomes require null intent")
        return self


class IntentEvalReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    schema_valid_count: int
    schema_valid_rate: float
    domain_status_accuracy: float
    intent_accuracy: float | None
    intent_macro_f1: float | None
    scenario_accuracy: float | None
    diagnostic_scenario_recall: float | None
    exact_match_rate: float
    confusion_matrix: dict[str, dict[str, int]]


def parallel_map(
    items: list[InputT], worker: Callable[[InputT], OutputT], *, max_workers: int
) -> list[OutputT]:
    """Map in input order with the provider-safe concurrency ceiling."""

    if not 1 <= max_workers <= 3:
        raise ValueError("max_workers must be between 1 and 3")
    if max_workers == 1:
        return [worker(item) for item in items]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        return list(executor.map(worker, items))


def prediction_from_routing(case_id: str, routing: dict[str, object] | None) -> IntentPrediction:
    """Normalize the strict Step-1 intent decision for scoring."""

    if routing is None:
        return IntentPrediction(
            caseId=case_id,
            invalidReason="routing was null or failed strict validation",
        )
    try:
        decision = RoutingDecision.model_validate(routing)
    except ValueError:
        return IntentPrediction(
            caseId=case_id,
            invalidReason="routing was null or failed strict validation",
        )
    return IntentPrediction(
        caseId=case_id,
        domainStatus=decision.domain_status,
        intent=decision.intent,
        diagnosticScenario=decision.diagnostic_scenario,
    )


def load_intent_cases(path: Path) -> list[IntentEvalCase]:
    """Load a JSONL dataset with useful line errors and unique case IDs."""

    cases: list[IntentEvalCase] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid JSON: {exc.msg}") from exc
        try:
            case = IntentEvalCase.model_validate(payload)
        except ValueError as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid case: {exc}") from exc
        if case.case_id in seen:
            raise ValueError(f"{path.name}:{line_number}: duplicate caseId {case.case_id}")
        seen.add(case.case_id)
        cases.append(case)
    if not cases:
        raise ValueError(f"{path.name}: dataset is empty")
    return cases


def score_intent_predictions(
    cases: list[IntentEvalCase], predictions: list[IntentPrediction]
) -> IntentEvalReport:
    """Score Step 1 only; later routing fields cannot affect these metrics."""

    by_id: dict[str, IntentPrediction] = {}
    for prediction in predictions:
        if prediction.case_id in by_id:
            raise ValueError(f"duplicate prediction for {prediction.case_id}")
        by_id[prediction.case_id] = prediction

    case_ids = {case.case_id for case in cases}
    missing = sorted(case_ids - by_id.keys())
    extra = sorted(by_id.keys() - case_ids)
    if missing:
        raise ValueError(f"missing predictions: {', '.join(missing)}")
    if extra:
        raise ValueError(f"predictions for unknown cases: {', '.join(extra)}")

    total = len(cases)
    valid = domain_correct = intent_correct = scenario_correct = exact = 0
    home_total = diagnostic_total = diagnostic_positive_total = diagnostic_positive_correct = 0
    confusion: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))

    for case in cases:
        prediction = by_id[case.case_id]
        predicted_intent = prediction.intent if prediction.invalid_reason is None else None
        predicted_domain = prediction.domain_status if prediction.invalid_reason is None else None
        predicted_scenario = (
            prediction.diagnostic_scenario if prediction.invalid_reason is None else None
        )
        if prediction.invalid_reason is None:
            valid += 1
        domain_match = predicted_domain == case.expected.domain_status
        domain_correct += int(domain_match)
        intent_match = domain_match and predicted_intent == case.expected.intent
        scenario_match = intent_match and predicted_scenario == case.expected.diagnostic_scenario
        if case.expected.domain_status == "HOME_ENERGY":
            home_total += 1
            intent_correct += int(intent_match)
            confusion[case.expected.intent or "INVALID"][predicted_intent or "INVALID"] += 1
        if case.expected.intent == "DIAGNOSIS":
            diagnostic_total += 1
            scenario_correct += int(scenario_match)
        if case.expected.diagnostic_scenario is not None:
            diagnostic_positive_total += 1
            diagnostic_positive_correct += int(scenario_match)
        exact += int(domain_match and intent_match and scenario_match)

    return IntentEvalReport(
        total=total,
        schema_valid_count=valid,
        schema_valid_rate=valid / total,
        domain_status_accuracy=domain_correct / total,
        intent_accuracy=intent_correct / home_total if home_total else None,
        intent_macro_f1=_macro_f1(cases, by_id),
        scenario_accuracy=scenario_correct / diagnostic_total if diagnostic_total else None,
        diagnostic_scenario_recall=(
            diagnostic_positive_correct / diagnostic_positive_total
            if diagnostic_positive_total
            else None
        ),
        exact_match_rate=exact / total,
        confusion_matrix={expected: dict(predicted) for expected, predicted in confusion.items()},
    )


def _macro_f1(
    cases: list[IntentEvalCase], predictions: dict[str, IntentPrediction]
) -> float | None:
    home_cases = [case for case in cases if case.expected.domain_status == "HOME_ENERGY"]
    labels = sorted({case.expected.intent for case in home_cases if case.expected.intent})
    if not labels:
        return None
    scores: list[float] = []
    for label in labels:
        true_positive = false_positive = false_negative = 0
        for case in home_cases:
            predicted = predictions[case.case_id]
            predicted_label = predicted.intent if predicted.invalid_reason is None else None
            expected_label = case.expected.intent
            true_positive += int(expected_label == label and predicted_label == label)
            false_positive += int(expected_label != label and predicted_label == label)
            false_negative += int(expected_label == label and predicted_label != label)
        denominator = 2 * true_positive + false_positive + false_negative
        scores.append(2 * true_positive / denominator if denominator else 0.0)
    return sum(scores) / len(scores)
