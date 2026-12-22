"""Publish recorded metrics as independent numeric feedback; no model calls."""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from langsmith import Client

from wattweave_energy_agent.config import Settings

KEYS = {
    "agent_latency_seconds": "latency_seconds",
    "agent_input_tokens": "prompt_tokens",
    "agent_output_tokens": "completion_tokens",
    "agent_total_tokens": "total_tokens",
    "agent_cost_usd": "total_cost",
    "agent_model_calls": "model_calls",
    "agent_tool_calls": "tool_calls",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, required=True)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--cache", action="store_true")
    args = parser.parse_args()
    keys = (
        {
            "agent_cached_input_tokens": "cached_input_tokens",
            "agent_uncached_input_tokens": "uncached_input_tokens",
            "agent_input_cache_hit_ratio": "input_cache_hit_ratio",
            "agent_cache_creation_input_tokens": "cache_creation_input_tokens",
        }
        if args.cache
        else KEYS
    )
    data = json.loads(args.metrics.read_text())
    digest = hashlib.sha256(args.metrics.read_bytes()).hexdigest()
    assert data["scope"] == "business_agent_only_judge_excluded"
    assert len({row["run_id"] for row in data["cases"]}) == len(data["cases"])
    if not args.apply:
        print(json.dumps({"cases": len(data["cases"]), "keys": keys, "apply": False}))
        return

    def publish(row):
        client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
        run = next(client.list_runs(run_ids=[row["run_id"]], select=["id", "session_id"]))
        assert str(run.session_id) == args.experiment_id
        before = list(client.list_feedback(run_ids=[row["run_id"]]))
        unrelated = {
            str(f.id): (f.key, f.score, f.value, f.comment) for f in before if f.key not in keys
        }
        records = []
        for key, field in keys.items():
            value = row[field]
            if value is None:
                continue
            fid = str(
                uuid5(NAMESPACE_URL, "wattweave-business-metrics-v1:" + row["run_id"] + ":" + key)
            )
            matches = [f for f in before if f.key == key]
            if matches:
                assert len(matches) == 1 and str(matches[0].id) == fid
                assert matches[0].score == round(value, 4), (key, "refuse different metric")
                if matches[0].value is None:
                    client.update_feedback(fid, value=str(value))
                else:
                    assert float(matches[0].value) == value
            else:
                client.create_feedback(
                    run_id=row["run_id"],
                    session_id=args.experiment_id,
                    key=key,
                    score=value,
                    value=str(value),
                    feedback_id=fid,
                    feedback_source_type="api",
                    comment="Business Agent metric; Judge excluded. Latency: Target wall time. "
                    "Cost: LangSmith recorded USD, not invoice verified. "
                    "Model/tool counts: business child runs; tools include knowledge reads.",
                    source_info={
                        "collector": "wattweave-business-metrics-v1",
                        "metrics_sha256": digest,
                        "case_id": row["case_id"],
                    },
                )
            records.append({"key": key, "score": value, "feedback_id": fid})
        after = list(client.list_feedback(run_ids=[row["run_id"]]))
        actual = {str(f.id): f for f in after}
        for record in records:
            assert actual[record["feedback_id"]].score == round(record["score"], 4)
            assert float(actual[record["feedback_id"]].value) == record["score"]
        for fid, original in unrelated.items():
            f = actual[fid]
            assert (f.key, f.score, f.value, f.comment) == original
        return {
            "case_id": row["case_id"],
            "run_id": row["run_id"],
            "feedback": records,
            "readback_verified": True,
            "other_feedback_preserved": True,
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = []
        for result in pool.map(publish, data["cases"]):
            rows.append(result)
            print("verified", result["case_id"], flush=True)
            args.receipt.write_text(
                json.dumps(
                    {
                        "experiment_id": args.experiment_id,
                        "metrics_sha256": digest,
                        "complete": len(rows) == len(data["cases"]),
                        "cases": rows,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
