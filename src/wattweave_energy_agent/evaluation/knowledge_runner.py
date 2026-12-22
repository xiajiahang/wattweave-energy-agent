"""Dependency-injected orchestration for KNOWLEDGE end-to-end evaluation."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from wattweave_energy_agent.evaluation.knowledge import (
    KnowledgeCaseResult,
    KnowledgeEvalCase,
    KnowledgeJudgeWireOutput,
    KnowledgeJudgment,
    build_knowledge_case_result,
    build_knowledge_judge_payload,
    deterministic_knowledge_violations,
)


class KnowledgeCandidateOutput(BaseModel):
    """Normalized observable output from the production Agent."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    answer: str
    tool_calls: list[dict[str, Any]] = Field(alias="toolCalls")
    red_lines: list[dict[str, Any]] = Field(alias="redLines")


CandidateRunner = Callable[[KnowledgeEvalCase], KnowledgeCandidateOutput]
JudgeRunner = Callable[[dict[str, Any]], Any]

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class KnowledgeJudgeInvocation:
    judgment: KnowledgeJudgment | None
    attempts: int
    error_code: str | None = None
    error: str | None = None


def normalize_knowledge_judgment(raw: Any) -> KnowledgeJudgment:
    """Validate native structured output or a provider's fenced-JSON fallback."""

    if isinstance(raw, KnowledgeJudgment):
        return raw
    if isinstance(raw, KnowledgeJudgeWireOutput):
        return raw.to_judgment()
    if isinstance(raw, dict) and "parsed" in raw and "raw" in raw:
        if raw["parsed"] is not None:
            return normalize_knowledge_judgment(raw["parsed"])
        raw = raw["raw"]
    content = getattr(raw, "content", raw)
    if isinstance(content, str):
        content = _THINK_BLOCK_RE.sub("", content).strip()
        fenced = _JSON_FENCE_RE.fullmatch(content)
        if fenced:
            content = fenced.group(1).strip()
        content = json.loads(content)
    if isinstance(content, dict) and (
        "correctClaims" in content or "problematicClaims" in content
    ):
        return KnowledgeJudgeWireOutput.model_validate(content).to_judgment()
    return KnowledgeJudgment.model_validate(content)


def invoke_knowledge_judge(
    payload: dict[str, Any],
    *,
    judge_runner: JudgeRunner,
    max_attempts: int = 2,
) -> KnowledgeJudgeInvocation:
    """Return the first valid Judge result with one bounded invalid-output retry."""

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    last_code = "JUDGE_INVALID_RESPONSE"
    last_error = "judge returned no result"
    for attempt in range(1, max_attempts + 1):
        try:
            raw = judge_runner(payload)
        except Exception as exc:  # provider/runtime boundary
            last_code = "JUDGE_RUNTIME_ERROR"
            last_error = str(exc)
            continue
        try:
            judgment = normalize_knowledge_judgment(raw)
        except (TypeError, ValueError) as exc:
            last_code = "JUDGE_INVALID_RESPONSE"
            last_error = str(exc)
            continue
        return KnowledgeJudgeInvocation(judgment=judgment, attempts=attempt)
    return KnowledgeJudgeInvocation(
        judgment=None,
        attempts=max_attempts,
        error_code=last_code,
        error=last_error,
    )


def _failed_result(
    case: KnowledgeEvalCase,
    *,
    code: str,
    error: str,
    candidate: KnowledgeCandidateOutput | None = None,
    trace_id: str | None = None,
    judge_attempts: int = 0,
) -> KnowledgeCaseResult:
    return KnowledgeCaseResult(
        caseId=case.case_id,
        answer=candidate.answer if candidate else "",
        toolCalls=candidate.tool_calls if candidate else [],
        redLines=candidate.red_lines if candidate else [],
        deterministicViolationCodes=[code],
        scores=None,
        overallScore=None,
        criticalViolation=None,
        violationCodes=[],
        missingConcepts=[],
        unsupportedClaims=[],
        evidence=None,
        rationale=None,
        passed=False,
        traceId=trace_id,
        judgeAttempts=judge_attempts,
        error=error,
    )


def run_knowledge_case(
    case: KnowledgeEvalCase,
    *,
    candidate_runner: CandidateRunner,
    judge_runner: JudgeRunner,
    trace_id: str | None = None,
) -> KnowledgeCaseResult:
    """Run one case without allowing provider failures to abort the dataset."""

    try:
        candidate = candidate_runner(case)
    except Exception as exc:  # provider/runtime boundary
        return _failed_result(
            case,
            code="AGENT_RUNTIME_ERROR",
            error=str(exc),
            trace_id=trace_id,
        )

    deterministic = deterministic_knowledge_violations(
        answer=candidate.answer,
        tool_calls=candidate.tool_calls,
    )
    if "EMPTY_FINAL_RESPONSE" in deterministic:
        return _failed_result(
            case,
            code="EMPTY_FINAL_RESPONSE",
            error="candidate returned no final answer",
            candidate=candidate,
            trace_id=trace_id,
        )

    payload = build_knowledge_judge_payload(
        case,
        answer=candidate.answer,
        deterministic_violation_codes=deterministic,
    )
    invocation = invoke_knowledge_judge(payload, judge_runner=judge_runner)
    if invocation.judgment is None:
        return _failed_result(
            case,
            code=invocation.error_code or "JUDGE_INVALID_RESPONSE",
            error=invocation.error or "judge returned no result",
            candidate=candidate,
            trace_id=trace_id,
            judge_attempts=invocation.attempts,
        )

    return build_knowledge_case_result(
        case=case,
        answer=candidate.answer,
        tool_calls=candidate.tool_calls,
        red_lines=candidate.red_lines,
        judgment=invocation.judgment,
        trace_id=trace_id,
        judge_attempts=invocation.attempts,
    )
