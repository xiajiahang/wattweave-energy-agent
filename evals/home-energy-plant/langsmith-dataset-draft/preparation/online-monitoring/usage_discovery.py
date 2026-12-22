"""Prepare a bounded Insights cohort through read-only LangSmith APIs."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings

PROJECT = "53b9ec86-3210-5e21-a3f7-891e67891f92"
SCOPE = (
    'and(eq(is_root,true),eq(run_type,"chain"),neq(status,"pending"),'
    'and(eq(metadata_key,"wattweave_traffic_source"),eq(metadata_value,"business")),'
    'and(eq(metadata_key,"wattweave_entrypoint"),eq(metadata_value,"http_chat")),'
    'and(eq(metadata_key,"wattweave_trace_role"),eq(metadata_value,"conversation_turn")))'
)
METADATA = (
    "wattweave_traffic_source",
    "wattweave_entrypoint",
    "wattweave_trace_role",
    "verification",
    "human_actor",
    "data_origin",
)


def exclusion_reason(row: dict, *, cohort_kind: str = "production") -> str | None:
    """Use recorded provenance, never infer test traffic from user wording."""
    metadata = row.get("metadata") or {}
    tags = set(row.get("tags") or [])
    if cohort_kind not in ("production", "human_dogfood"):
        raise ValueError("Unsupported usage cohort")
    if cohort_kind == "human_dogfood":
        if not (
            metadata.get("verification") == "human_dogfood"
            and metadata.get("human_actor") is True
            and metadata.get("data_origin") == "synthetic_six_month_household"
        ):
            return "outside_human_trial"
    elif metadata.get("verification") or tags.intersection({"verification", "synthetic"}):
        return "controlled_validation"
    if any(f["key"] == "monitoring_validation" for f in row.get("feedback", [])):
        return "controlled_validation"
    if row.get("run_type") != "chain":
        return "not_conversation_chain"
    if not row.get("end_time"):
        return "pending"
    if metadata.get("wattweave_traffic_source") != "business":
        return "outside_business_scope"
    if metadata.get("wattweave_entrypoint") != "http_chat":
        return "outside_http_scope"
    if metadata.get("wattweave_trace_role") != "conversation_turn":
        return "outside_turn_scope"
    return None


def summarize(rows: list[dict], *, cohort_kind: str = "production") -> dict:
    exclusions = Counter()
    eligible = []
    for row in rows:
        reason = exclusion_reason(row, cohort_kind=cohort_kind)
        if reason:
            exclusions[reason] += 1
        else:
            eligible.append(row["run_id"])
    return {
        "observed_root_runs": len(rows),
        "eligible_run_ids": eligible,
        "eligible_count": len(eligible),
        "excluded": dict(exclusions),
        "real_user_traffic_verified": False,
        "cohort_status": "needs_origin_review" if eligible else "no_eligible_traces",
    }


def normalize_window(start_text: str, end_text: str):
    start, end = (datetime.fromisoformat(x) for x in (start_text, end_text))
    if not start.tzinfo or not end.tzinfo or end <= start:
        raise ValueError("Require an increasing window with explicit timezones")
    return start.astimezone(UTC), end.astimezone(UTC)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", choices=["production", "human_dogfood"], default="production")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        start, end = normalize_window(args.start, args.end)
    except ValueError as error:
        parser.error(str(error))
    if args.output.exists():
        parser.error("Output exists; use a new observation directory")
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        # Exhaust the SDK iterator; do not silently truncate the observation cohort.
        runs = client.list_runs(
            project_id=PROJECT,
            is_root=True,
            start_time=start,
            filter=f'lt(start_time,"{end.isoformat()}")',
        )
        rows = []
        for run in runs:
            feedback = list(client.list_feedback(run_ids=[run.id]))
            metadata = (run.extra or {}).get("metadata") or {}
            rows.append(
                {
                    "run_id": str(run.id),
                    "run_type": run.run_type,
                    "end_time": run.end_time.isoformat() if run.end_time else None,
                    "start_time": run.start_time.isoformat(),
                    "tags": run.tags,
                    "metadata": {k: metadata[k] for k in METADATA if k in metadata},
                    "feedback": [{"key": f.key, "value": f.value} for f in feedback],
                }
            )
        report = {
            "project_id": PROJECT,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "pagination_exhausted": True,
            "read_only": True,
            "source_kind": args.cohort,
            "root_runs": rows,
            **summarize(rows, cohort_kind=args.cohort),
        }
        args.output.mkdir(parents=True)
        (args.output / "cohort.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        print(json.dumps({k: v for k, v in report.items() if k != "root_runs"}))
    finally:
        client.close()


if __name__ == "__main__":
    main()
