#!/usr/bin/env python3
"""Run the real Agent in ROUTING_ONLY mode and score Step-1 intent output."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from langchain_core.tracers.langchain import wait_for_all_tracers

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import get_settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.intent import (
    IntentPrediction,
    load_intent_cases,
    parallel_map,
    prediction_from_routing,
    score_intent_predictions,
)
from wattweave_energy_agent.observability.tracing import configure_langsmith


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
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()

    cases = load_intent_cases(args.dataset)
    if args.limit is not None:
        if args.limit < 1:
            parser.error("--limit must be at least 1")
        cases = cases[: args.limit]

    settings = get_settings().model_copy(update={"harness_mode": "ROUTING_ONLY"})
    tracing_enabled = configure_langsmith(settings)
    tracing_status = "enabled" if tracing_enabled else "disabled"
    print(f"LangSmith tracing: {tracing_status} (project={settings.langsmith_project})")

    def evaluate_case(case) -> IntentPrediction:
        context = _runtime_context(case.input.app_context)
        handle = create_home_energy_agent(settings=settings)
        response = handle.invoke(
            {"messages": [message.model_dump() for message in case.input.messages]},
            context,
        )
        prediction = prediction_from_routing(case.case_id, response.routing)
        label = prediction.intent or prediction.domain_status or "INVALID"
        print(f"{case.case_id}: {label}", flush=True)
        return prediction

    predictions = parallel_map(
        cases,
        evaluate_case,
        max_workers=args.concurrency,
    )

    report = score_intent_predictions(cases, predictions)
    artifact = {
        "dataset": str(args.dataset),
        "model": settings.model,
        "predictions": [prediction.model_dump(by_alias=True) for prediction in predictions],
        "report": report.model_dump(),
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
