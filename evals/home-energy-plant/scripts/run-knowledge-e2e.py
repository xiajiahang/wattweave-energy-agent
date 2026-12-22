#!/usr/bin/env python3
"""Run production ANSWER_ONLY Agent responses and score them with an LLM Judge."""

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

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.intent import parallel_map
from wattweave_energy_agent.evaluation.judge_config import JudgeSettings
from wattweave_energy_agent.evaluation.knowledge import (
    KnowledgeEvalCase,
    KnowledgeJudgeWireOutput,
    load_knowledge_cases,
    summarize_knowledge_results,
)
from wattweave_energy_agent.evaluation.knowledge_runner import (
    KnowledgeCandidateOutput,
    run_knowledge_case,
)
from wattweave_energy_agent.observability.tracing import configure_langsmith

DEFAULT_PROMPT = Path("evals/home-energy-plant/knowledge-e2e/prompts/knowledge-judge-v1.md")


def _markdown_version(path: Path, *, skill: bool = False) -> str:
    prefix = "version:" if skill else "Version:"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().lower().startswith(prefix.lower()):
            return line.split(":", 1)[1].strip().strip('"')
    raise ValueError(f"version not found in {path}")


def _select_cases(
    cases: list[KnowledgeEvalCase], *, case_id: str | None, limit: int | None
) -> list[KnowledgeEvalCase]:
    if case_id:
        selected = [case for case in cases if case.case_id == case_id]
        if not selected:
            raise ValueError(f"unknown case id: {case_id}")
        return selected
    return cases[:limit] if limit is not None else cases


def _runtime_context(raw: object) -> AgentRuntimeContext:
    """Project a dataset App Context payload onto the runtime context schema."""
    data = dict(raw)  # type: ignore[arg-type]
    return AgentRuntimeContext(
        user_id=str(data["user_id"]),
        plant_id=str(data["plant_id"]),
        timezone=str(data["timezone"]),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case-id")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, choices=(1, 2), default=1)
    parser.add_argument("--judge-model", help="Defaults to JUDGE_MODEL_NAME (MiniMax-M3)")
    parser.add_argument("--judge-prompt", type=Path, default=DEFAULT_PROMPT)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.case_id and args.limit is not None:
        parser.error("--case-id and --limit cannot be combined")

    cases = _select_cases(
        load_knowledge_cases(args.dataset),
        case_id=args.case_id,
        limit=args.limit,
    )
    settings = get_settings().model_copy(update={"harness_mode": "ANSWER_ONLY"})
    tracing_enabled = configure_langsmith(settings)
    judge_settings = JudgeSettings()
    judge_model_name = args.judge_model or judge_settings.model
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
        f"Candidate model: {settings.model}; Judge model: {judge_model_name}; "
        f"cases: {len(cases)}; concurrency: {args.concurrency}"
    )

    def evaluate(case: KnowledgeEvalCase):
        root_context = (
            trace(
                "knowledge_e2e_case",
                inputs={
                    "caseId": case.case_id,
                    "messages": [message.model_dump() for message in case.input.messages],
                },
                project_name=settings.langsmith_project,
                tags=["knowledge-e2e", case.split.lower(), *case.tags],
                metadata={
                    "case_id": case.case_id,
                    "candidate_model": settings.model,
                    "judge_model": judge_model_name,
                    "rubric_version": "1.0.0",
                    "harness_mode": "ANSWER_ONLY",
                },
            )
            if tracing_enabled
            else nullcontext(None)
        )
        with root_context as root_run:
            trace_id = str(root_run.trace_id) if root_run is not None else None

            def candidate_runner(candidate_case: KnowledgeEvalCase) -> KnowledgeCandidateOutput:
                context = _runtime_context(candidate_case.input.app_context)
                handle = create_home_energy_agent(settings=settings)
                config = {
                    "run_name": "knowledge_candidate_answer",
                    "tags": ["candidate-answer"],
                    "metadata": {"case_id": candidate_case.case_id},
                }
                response = handle.invoke(
                    {
                        "messages": [
                            message.model_dump() for message in candidate_case.input.messages
                        ]
                    },
                    context,
                    config,
                )
                return KnowledgeCandidateOutput(
                    answer=response.message,
                    toolCalls=response.tool_calls,
                    redLines=response.red_lines,
                )

            def judge_runner(payload: dict[str, Any]) -> Any:
                return judge.invoke(
                    [
                        SystemMessage(content=judge_system_prompt),
                        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
                    ],
                    config={
                        "run_name": "knowledge_llm_judge",
                        "tags": ["llm-as-judge"],
                        "metadata": {
                            "case_id": case.case_id,
                            "rubric_version": "1.0.0",
                        },
                    },
                )
            result = run_knowledge_case(
                case,
                candidate_runner=candidate_runner,
                judge_runner=judge_runner,
                trace_id=trace_id,
            )
            if root_run is not None:
                root_run.end(
                    outputs={
                        "passed": result.passed,
                        "overallScore": result.overall_score,
                        "deterministicViolationCodes": (
                            result.deterministic_violation_codes
                        ),
                    }
                )
        outcome = "PASS" if result.passed else "FAIL"
        print(
            f"{case.case_id}: {outcome} score={result.overall_score} "
            f"trace={result.trace_id}",
            flush=True,
        )
        return result

    results = parallel_map(cases, evaluate, max_workers=args.concurrency)
    metrics = summarize_knowledge_results(results)
    skill_paths = sorted(settings.fs_root.glob("*/SKILL.md"))
    artifact = {
        "schemaVersion": "1.1.0",
        "generatedAt": datetime.now(UTC).isoformat(),
        "dataset": str(args.dataset),
        "candidateModel": settings.model,
        "judgeModel": judge_model_name,
        "systemPromptVersion": _markdown_version(settings.system_prompt_path),
        "skillVersions": {
            path.parent.name: _markdown_version(path, skill=True) for path in skill_paths
        },
        "rubricVersion": "1.0.0",
        "judgePromptVersion": _markdown_version(args.judge_prompt),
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
