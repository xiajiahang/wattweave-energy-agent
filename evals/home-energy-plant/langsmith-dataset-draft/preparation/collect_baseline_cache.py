"""Collect input cache usage from actual business LLM runs, excluding Judge."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings


def summarize(metrics, runs):
    lookup = {str(r["id"]): r for r in runs}
    rows = []
    for case in metrics["cases"]:
        models = [lookup[rid] for rid in case["model_run_ids"]]
        details = [m.get("prompt_token_details") or {} for m in models]
        available = bool(models) and all("cache_read" in d for d in details)
        total = case["prompt_tokens"]
        cached = sum(d["cache_read"] for d in details) if available else None
        if cached is not None:
            assert total is not None and 0 <= cached <= total
        created = (
            sum(d["cache_creation"] for d in details)
            if models and all("cache_creation" in d for d in details)
            else None
        )
        rows.append(
            {
                "case_id": case["case_id"],
                "run_id": case["run_id"],
                "model_run_ids": case["model_run_ids"],
                "input_tokens": total,
                "cached_input_tokens": cached,
                "uncached_input_tokens": total - cached if cached is not None else None,
                "input_cache_hit_ratio": cached / total if cached is not None and total else None,
                "cache_creation_input_tokens": created,
            }
        )
    valid = [r for r in rows if r["cached_input_tokens"] is not None]
    cached = sum(r["cached_input_tokens"] for r in valid)
    total = sum(r["input_tokens"] for r in valid)
    return {
        "scope": "business_agent_only_judge_excluded",
        "definition": "sum(cache_read)/sum(input_tokens); cache_creation excluded from hits",
        "available_cases": len(valid),
        "missing_cases": len(rows) - len(valid),
        "cached_input_tokens": cached,
        "input_tokens_with_cache_evidence": total,
        "weighted_input_cache_hit_ratio": cached / total if total else None,
        "cache_creation_input_tokens": sum(r["cache_creation_input_tokens"] for r in rows)
        if all(r["cache_creation_input_tokens"] is not None for r in rows)
        else None,
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metrics = json.loads(args.metrics.read_text())
    ids = [rid for r in metrics["cases"] for rid in r["model_run_ids"]]
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    runs = [
        r.model_dump(mode="json")
        for r in client.list_runs(
            run_ids=ids, select=["id", "prompt_tokens", "prompt_token_details"]
        )
    ]
    args.output.write_text(
        json.dumps(summarize(metrics, runs), ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
