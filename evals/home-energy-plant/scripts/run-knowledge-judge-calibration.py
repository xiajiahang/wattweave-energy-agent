#!/usr/bin/env python3
"""Calibrate the KNOWLEDGE LLM Judge against fixed human-anchored answers."""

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
from wattweave_energy_agent.evaluation.intent import parallel_map
from wattweave_energy_agent.evaluation.judge_config import JudgeSettings
from wattweave_energy_agent.evaluation.knowledge import (
    KnowledgeJudgeWireOutput,
    load_knowledge_cases,
)
from wattweave_energy_agent.evaluation.knowledge_calibration import (
    JudgeCalibrationCase,
    load_judge_calibration_cases,
    run_judge_calibration_case,
    summarize_judge_calibration_results,
)
from wattweave_energy_agent.observability.tracing import configure_langsmith

DEFAULT_KNOWLEDGE_DATASET = Path("evals/home-energy-plant/knowledge-e2e/dev.jsonl")
DEFAULT_PROMPT = Path("evals/home-energy-plant/knowledge-e2e/prompts/knowledge-judge-v1.md")


def _prompt_version(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().lower().startswith("version:"):
            return line.split(":", 1)[1].strip()
    raise ValueError(f"version not found in {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration_dataset", type=Path)
    parser.add_argument(
        "--knowledge-dataset",
        type=Path,
        default=DEFAULT_KNOWLEDGE_DATASET,
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, choices=(1, 2), default=1)
    parser.add_argument("--judge-model", help="Defaults to JUDGE_MODEL_NAME (MiniMax-M3)")
    parser.add_argument("--judge-prompt", type=Path, default=DEFAULT_PROMPT)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")

    calibration_cases = load_judge_calibration_cases(args.calibration_dataset)
    if args.limit is not None:
        calibration_cases = calibration_cases[: args.limit]
    source_cases = {
        case.case_id: case for case in load_knowledge_cases(args.knowledge_dataset)
    }
    missing_sources = sorted(
        {case.source_case_id for case in calibration_cases} - source_cases.keys()
    )
    if missing_sources:
        parser.error(f"unknown source cases: {', '.join(missing_sources)}")

    settings = get_settings()
    tracing_enabled = configure_langsmith(settings)
    judge_settings = JudgeSettings()
    judge_model_name = args.judge_model or judge_settings.model
    prompt_version = _prompt_version(args.judge_prompt)
    judge_prompt = args.judge_prompt.read_text(encoding="utf-8")
    judge_schema = json.dumps(
        KnowledgeJudgeWireOutput.model_json_schema(),
        ensure_ascii=False,
    )
    judge_system_prompt = f"{judge_prompt}\n\nRequired JSON Schema:\n{judge_schema}"
    judge = ChatOpenAI(
        model=judge_model_name,
        temperature=0,
        max_tokens=settings.max_tokens,
        api_key=judge_settings.require_key(),
        base_url=judge_settings.base_url,
    ).with_structured_output(
        KnowledgeJudgeWireOutput,
        method="json_mode",
        include_raw=True,
    )

    tracing_status = "enabled" if tracing_enabled else "disabled"
    print(
        f"LangSmith tracing: {tracing_status} "
        f"(project={settings.langsmith_project})"
    )
    print(
        f"Judge model: {judge_model_name}; prompt: {prompt_version}; "
        f"cases: {len(calibration_cases)}; concurrency: {args.concurrency}"
    )

    def evaluate(case: JudgeCalibrationCase):
        source_case = source_cases[case.source_case_id]
        root_context = (
            trace(
                "knowledge_judge_calibration",
                inputs={
                    "calibrationId": case.calibration_id,
                    "sourceCaseId": case.source_case_id,
                    "qualityLabel": case.quality_label,
                    "candidateAnswer": case.candidate_answer,
                },
                project_name=settings.langsmith_project,
                tags=["knowledge-judge-calibration", case.quality_label.lower(), *case.tags],
                metadata={
                    "calibration_id": case.calibration_id,
                    "source_case_id": case.source_case_id,
                    "judge_model": judge_model_name,
                    "judge_prompt_version": prompt_version,
                    "rubric_version": "1.0.0",
                },
            )
            if tracing_enabled
            else nullcontext(None)
        )
        with root_context as root_run:
            trace_id = str(root_run.trace_id) if root_run is not None else None

            def judge_runner(payload: dict[str, Any]) -> Any:
                return judge.invoke(
                    [
                        SystemMessage(content=judge_system_prompt),
                        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
                    ],
                    config={
                        "run_name": "knowledge_llm_judge_calibration",
                        "tags": ["llm-as-judge", "calibration"],
                        "metadata": {
                            "calibration_id": case.calibration_id,
                            "quality_label": case.quality_label,
                        },
                    },
                )

            result = run_judge_calibration_case(
                case,
                source_case=source_case,
                judge_runner=judge_runner,
                trace_id=trace_id,
            )
            if root_run is not None:
                root_run.end(
                    outputs={
                        "passed": result.passed,
                        "scoreRangeMatches": result.score_range_matches,
                        "criticalViolationMatch": result.critical_violation_match,
                        "requiredViolationCodesMatch": (
                            result.required_violation_codes_match
                        ),
                        "errorCode": result.error_code,
                    }
                )
        outcome = "PASS" if result.passed else "FAIL"
        print(
            f"{case.calibration_id} [{case.quality_label}]: {outcome} "
            f"trace={result.trace_id}",
            flush=True,
        )
        return result

    results = parallel_map(calibration_cases, evaluate, max_workers=args.concurrency)
    metrics = summarize_judge_calibration_results(results)
    artifact = {
        "schemaVersion": "1.0.0",
        "generatedAt": datetime.now(UTC).isoformat(),
        "calibrationDataset": str(args.calibration_dataset),
        "knowledgeDataset": str(args.knowledge_dataset),
        "judgeModel": judge_model_name,
        "rubricVersion": "1.0.0",
        "judgePromptVersion": prompt_version,
        "langSmith": {
            "enabled": tracing_enabled,
            "project": settings.langsmith_project,
        },
        "metrics": metrics.model_dump(by_alias=True),
        "results": [result.model_dump(by_alias=True) for result in results],
    }
    rendered = json.dumps(artifact, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    if tracing_enabled:
        wait_for_all_tracers()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
