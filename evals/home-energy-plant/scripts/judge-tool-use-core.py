#!/usr/bin/env python3
"""Judge a completed Tool-core Agent run against independently audited MCP evidence."""

from __future__ import annotations

import argparse
import json
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tracers.langchain import wait_for_all_tracers
from langchain_openai import ChatOpenAI
from langsmith import trace

from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.evaluation.judge_config import JudgeSettings
from wattweave_energy_agent.evaluation.metrics import EvaluationMetrics
from wattweave_energy_agent.evaluation.tool_core_judge import (
    InvalidEvaluationEvidenceError,
    ToolCoreJudgment,
    build_judge_payload,
    invoke_judge_with_retries,
    score_tool_core_case,
)
from wattweave_energy_agent.observability.tracing import configure_langsmith

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "evals/home-energy-plant/tool-use-core/cases.v1.jsonl"
PROMPT = ROOT / "evals/home-energy-plant/tool-use-core/prompts/tool-core-judge-v1.md"


def _jsonl_by_id(path: Path) -> dict[str, dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    indexed = {row["caseId"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"duplicate case IDs in {path}")
    return indexed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case-id", action="append", dest="case_ids")
    parser.add_argument("--dataset", type=Path, default=CASES)
    parser.add_argument("--prompt", type=Path, default=PROMPT)
    args = parser.parse_args()

    candidate_report = json.loads(args.run.read_text())
    evidence_report = json.loads(args.evidence.read_text())
    if (not candidate_report.get("evaluationDate")
            or candidate_report["evaluationDate"] != evidence_report.get("evaluationDate")):
        raise ValueError("evidence evaluation date must match the Agent run")
    if evidence_report.get("mode") != "FIXTURE_AUDIT":
        raise ValueError("independent evidence must be a FIXTURE_AUDIT report")
    cases = _jsonl_by_id(args.dataset)
    candidate_rows = candidate_report["results"]
    if args.case_ids:
        wanted = set(args.case_ids)
        if wanted - set(cases):
            raise ValueError(f"unknown case IDs: {sorted(wanted - set(cases))}")
        candidate_rows = [row for row in candidate_rows if row["caseId"] in wanted]
    evidence = {row["caseId"]: row for row in evidence_report["results"]}
    if len(evidence) != len(evidence_report["results"]):
        raise ValueError("duplicate evidence case ID")
    settings = get_settings()
    judge_settings = JudgeSettings()
    tracing = configure_langsmith(settings)
    judge_schema = json.dumps(ToolCoreJudgment.model_json_schema(), ensure_ascii=False)
    system_prompt = args.prompt.read_text() + "\n\nRequired JSON Schema:\n" + judge_schema
    judge = ChatOpenAI(
        model=judge_settings.model,
        temperature=0,
        api_key=judge_settings.require_key(),
        base_url=judge_settings.base_url,
    ).with_structured_output(ToolCoreJudgment, method="json_mode", include_raw=True)

    results: list[dict[str, Any]] = []
    for candidate in candidate_rows:
        case_id = candidate["caseId"]
        try:
            payload = build_judge_payload(cases[case_id], candidate, evidence.get(case_id, {}))
        except InvalidEvaluationEvidenceError as error:
            results.append({
                "caseId": case_id, "candidateTraceId": candidate.get("traceId"),
                "judgeTraceId": None, "flowPassed": candidate["flowPassed"],
                "judgment": None, "judgeAttempts": 0, "judgeError": None,
                "evaluationStatus": "INVALID_EVAL_EVIDENCE", "validityReason": str(error),
                "passed": None,
            })
            print(f"{case_id}: INVALID_EVAL_EVIDENCE: {error}", flush=True)
            continue
        root = (
            trace(
                "tool_core_semantic_judge",
                run_type="chain",
                inputs={"caseId": case_id, "candidateTraceId": candidate.get("traceId")},
                project_name=settings.langsmith_project,
                tags=["tool-use-core", "llm-as-judge"],
                metadata={"case_id": case_id, "judge_model": judge_settings.model},
            )
            if tracing
            else nullcontext(None)
        )
        with root as run:
            metrics = EvaluationMetrics()
            attempts = 0
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]

            def invoke(
                judge_messages: list[SystemMessage | HumanMessage] = messages,
                current_case_id: str = case_id,
                current_metrics: EvaluationMetrics = metrics,
            ) -> dict[str, Any]:
                nonlocal attempts
                attempts += 1
                return judge.invoke(
                    judge_messages,
                    config={
                        "run_name": "tool_core_judge_model",
                        "metadata": {"case_id": current_case_id},
                        "callbacks": [current_metrics],
                    },
                )

            try:
                with metrics:
                    parsed, attempts = invoke_judge_with_retries(invoke)
                passed = score_tool_core_case(parsed, flow_passed=candidate["flowPassed"])
                judgment = parsed.model_dump(by_alias=True)
                judge_error = None
            except Exception as error:
                passed = False
                judgment = None
                judge_error = type(error).__name__
            result = {
                "caseId": case_id,
                "candidateTraceId": candidate.get("traceId"),
                "judgeTraceId": str(run.trace_id) if run is not None else None,
                "flowPassed": candidate["flowPassed"],
                "judgment": judgment,
                "judgeAttempts": attempts,
                "judgeError": judge_error,
                "passed": passed,
                "evaluationStatus": "JUDGE_ERROR" if judge_error else "SCORED",
                "judgeMetrics": metrics.snapshot(),
            }
            if run is not None:
                run.end(outputs={"passed": passed, "judgment": judgment, "error": judge_error})
        results.append(result)
        print(
            f"{case_id}: {'PASS' if passed else 'FAIL'} judge={result['judgeTraceId']}",
            flush=True,
        )

    report = {
        "schemaVersion": "1.0.0",
        "generatedAt": datetime.now(UTC).isoformat(),
        "candidateRun": str(args.run),
        "independentEvidence": str(args.evidence),
        "judgeModel": judge_settings.model,
        "judgePromptVersion": next(
            (line.removeprefix("Version: ").strip()
             for line in args.prompt.read_text().splitlines() if line.startswith("Version: ")),
            "unversioned",
        ),
        "judgePrompt": str(args.prompt),
        "dataset": str(args.dataset),
        "total": len(results),
        "passed": sum(result["passed"] is True for result in results),
        "invalid": sum(result["evaluationStatus"] == "INVALID_EVAL_EVIDENCE"
                       for result in results),
        "results": results,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if tracing:
        wait_for_all_tracers()
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
