"""Read-only cost/efficiency supplement; never reruns models or changes feedback."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean, quantiles

from langsmith import Client

from wattweave_energy_agent.config import Settings

FIELDS = [
    "id",
    "trace_id",
    "parent_run_id",
    "session_id",
    "run_type",
    "name",
    "start_time",
    "end_time",
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
    "total_cost",
    "prompt_cost",
    "completion_cost",
]


def distribution(values):
    if not values:
        return None
    return {
        "n": len(values),
        "mean": mean(values),
        "p50": quantiles(values, n=100, method="inclusive")[49] if len(values) > 1 else values[0],
        "p95": quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0],
        "max": max(values),
    }


def summarize(roots, children, cases):
    assert len({r["id"] for r in roots}) == len(cases)
    assert len({r["id"] for r in children}) == len(children)
    rows = []
    for case in cases:
        root = next(r for r in roots if r["id"] == case["run_id"])
        nodes = [r for r in children if r["trace_id"] == root["trace_id"]]
        models = [r for r in nodes if r["run_type"] == "llm"]
        tools = [r for r in nodes if r["run_type"] == "tool"]
        row = {
            "case_id": case["case_id"],
            "run_id": root["id"],
            "latency_seconds": (
                datetime.fromisoformat(root["end_time"])
                - datetime.fromisoformat(root["start_time"])
            ).total_seconds(),
            "model_calls": len(models),
            "tool_calls": len(tools),
            "model_run_ids": [r["id"] for r in models],
            "tool_run_ids": [r["id"] for r in tools],
        }
        for field in ["prompt_tokens", "completion_tokens", "total_tokens", "total_cost"]:
            valid = bool(models) and all(
                r.get(field) is not None and (r.get("total_tokens") or 0) > 0 for r in models
            )
            row[field] = (
                (
                    float(sum(Decimal(str(r[field])) for r in models))
                    if field == "total_cost"
                    else sum(r[field] for r in models)
                )
                if valid
                else None
            )
        rows.append(row)
    metrics = {}
    for field in [
        "latency_seconds",
        "model_calls",
        "tool_calls",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "total_cost",
    ]:
        values = [r[field] for r in rows if r[field] is not None]
        metrics[field] = {
            "available_cases": len(values),
            "missing_cases": len(rows) - len(values),
            "distribution": distribution(values),
            "total": sum(values) if len(values) == len(rows) else None,
        }
    return {
        "scope": "business_agent_only_judge_excluded",
        "currency": "USD",
        "cost_source": "LangSmith recorded LLM run cost; no local price substitution",
        "latency_scope": "experiment Target root wall time; not HTTP or first-token latency",
        "percentile_method": "inclusive linear interpolation",
        "quality_gate": "accepted baseline-v1: 46 cases; includes X09 authorized recovery",
        "thresholds": None,
        "metrics": metrics,
        "cases": rows,
        "cost_per_accepted_case_usd": metrics["total_cost"]["total"] / len(rows)
        if metrics["total_cost"]["total"] is not None
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--business-project", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads((args.folder / "results.json").read_text())
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    roots = [
        r.model_dump(mode="json")
        for r in client.list_runs(run_ids=[r["run_id"] for r in cases], select=FIELDS)
    ]
    traces = [r["trace_id"] for r in roots]
    children = [
        r.model_dump(mode="json")
        for r in client.list_runs(
            project_id=args.business_project,
            filter="and(in(trace_id, " + json.dumps(traces) + '), in(run_type, ["llm", "tool"]))',
            select=FIELDS,
        )
    ]
    result = summarize(roots, children, cases)
    result["business_project_id"] = args.business_project
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
