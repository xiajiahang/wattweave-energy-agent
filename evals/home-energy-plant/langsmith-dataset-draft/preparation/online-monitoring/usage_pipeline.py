"""Usage extraction contracts and manual aggregation; never grades or promotes cases."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from jsonschema import ValidationError, validate
from langsmith import Client

from wattweave_energy_agent.config import Settings

BASE = Path(__file__).resolve().parents[2]
ARTIFACTS = BASE / "platform/online-monitoring/usage-discovery"
FIELDS = (
    "online_usage_status",
    "online_usage_goals",
    "online_usage_variants",
    "online_usage_findings",
)
EXTRACTION_SCHEMA = {
    "title": "WATTWEAVE_Usage_Extraction_v1",
    "type": "object",
    "properties": {
        FIELDS[0]: {"type": "string", "enum": ["ready", "insufficient_context"]},
        **{k: {"type": "string"} for k in FIELDS[1:]},
    },
    "required": list(FIELDS),
    "additionalProperties": False,
}
PATTERN_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["usage", "potential_issue"]},
        **{
            k: {"type": "string", "minLength": 1}
            for k in ("title", "description", "coverage_suggestion", "suggested_action")
        },
        **{
            k: {"type": "array", "items": {"type": "string"}, "minItems": 1}
            for k in ("member_run_ids", "representative_run_ids")
        },
    },
    "required": [
        "kind",
        "title",
        "description",
        "member_run_ids",
        "representative_run_ids",
        "coverage_suggestion",
        "suggested_action",
    ],
    "additionalProperties": False,
}
BATCH_SCHEMA = {
    "title": "WATTWEAVE_Usage_Patterns_v1",
    "type": "object",
    "properties": {"patterns": {"type": "array", "items": PATTERN_SCHEMA}},
    "required": ["patterns"],
    "additionalProperties": False,
}


def save(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def extraction_status(value):
    try:
        validate(value, EXTRACTION_SCHEMA)
    except ValidationError:
        return "missing_or_invalid"
    if value["online_usage_status"] == "insufficient_context":
        return "insufficient_context"
    return "ready" if value["online_usage_goals"].strip() else "missing_or_invalid"


def latest_extraction(feedback):
    """Do not join fields from different model executions into a fake valid result."""
    own = [f for f in feedback if f.get("key") in FIELDS]
    if not own:
        return None
    latest = max(own, key=lambda f: f.get("created_at") or "")
    source = latest.get("source_run_id")
    if not source:
        # Native rule feedback carries the evaluator execution in __run.run_id.
        source = (
            ((latest.get("feedback_source") or {}).get("metadata") or {})
            .get("__run", {})
            .get("run_id")
        )

    def same_execution(f):
        other = f.get("source_run_id") or (
            ((f.get("feedback_source") or {}).get("metadata") or {}).get("__run", {}).get("run_id")
        )
        return source and other == source

    if not source:
        return None
    return {f["key"]: f.get("value") for f in own if same_execution(f)}


def finalize_patterns(value, analyzed_ids, total_eligible):
    validate(value, BATCH_SCHEMA)
    allowed = set(analyzed_ids)
    if len(allowed) != len(analyzed_ids):
        raise ValueError("Duplicate analyzed IDs")
    if len(allowed) > total_eligible:
        raise ValueError("Analyzed cohort exceeds eligible denominator")
    usage_coverage = set()
    output = []
    for pattern in value["patterns"]:
        members = set(pattern["member_run_ids"])
        representatives = set(pattern["representative_run_ids"])
        if not members <= allowed or not representatives <= members:
            raise ValueError("Pattern contains unknown members or unrelated representatives")
        if pattern["kind"] == "usage":
            usage_coverage.update(members)
        output.append(
            {
                **pattern,
                "member_run_ids": sorted(members),
                "representative_run_ids": sorted(representatives),
                "count": len(members),
                "eligible_turn_fraction": len(members) / total_eligible,
                "analyzed_turn_fraction": len(members) / len(allowed),
                "human_review_status": "pending",
            }
        )
    if usage_coverage != allowed:
        raise ValueError("Usage patterns must account for every analyzed turn")
    return output


def call_platform(client, registration, context, output):
    """Use the selected platform model unchanged; persist raw result before parsing."""
    body = {
        "display_name": "WATTWEAVE Usage Discovery — manual controlled execution",
        "sampling_rate": 1.0,
        "session_id": "b4fd14eb-68ba-53ad-b984-b214f6ae5a8b",
        "evaluators": [
            {
                "structured": {
                    "hub_ref": registration["prompt_handle"] + ":" + registration["prompt_commit"],
                    "variable_mapping": {
                        registration["variable"]: "input." + registration["variable"]
                    },
                }
            }
        ],
        "test_inputs": {registration["variable"]: json.dumps(context, ensure_ascii=False)},
        "test_outputs": {},
    }
    result = client.request_with_retries(
        "POST",
        "/runs/rules/validate",
        json=body,
        request_kwargs={"timeout": 180},
    ).json()
    save(output, result)
    if not isinstance(result, list) or not result or result[-1].get("error"):
        raise ValueError("Platform execution failed; inspect saved raw result")
    return result[-1].get("outputs"), result[-1].get("id")


def collect(client, cohort, registration, *, controlled_validation=False):
    if cohort.get("project_id") != registration["project_id"]:
        raise ValueError("Unexpected cohort project")
    cohort_kind = cohort.get("source_kind", "production")
    if cohort_kind not in ("production", "human_dogfood"):
        raise ValueError("Unsupported usage cohort")
    if controlled_validation and cohort_kind != "production":
        raise ValueError("Human trial and synthetic protocol modes cannot be mixed")
    ids = cohort["eligible_run_ids"]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate cohort root IDs")
    records, excluded = [], []
    for run_id in ids:
        root = client.read_run(run_id)
        start = datetime.fromisoformat(cohort["window_start"])
        end = datetime.fromisoformat(cohort["window_end"])
        if not start <= root.start_time < end:
            raise ValueError("Cohort root outside fixed observation window")
        feedback = [f.model_dump(mode="json") for f in client.list_feedback(run_ids=[run_id])]
        # Recheck provenance: validation markers can be added after initial inventory.
        from usage_discovery import exclusion_reason

        reason = exclusion_reason(
            {
                "run_type": root.run_type,
                "end_time": root.end_time,
                "metadata": (root.extra or {}).get("metadata", {}),
                "tags": root.tags,
                "feedback": feedback,
            },
            cohort_kind=cohort_kind,
        )
        if root.parent_run_id or str(root.session_id) != registration["project_id"]:
            raise ValueError("Cohort root/project mismatch")
        if controlled_validation:
            if reason != "controlled_validation":
                raise ValueError("Controlled collection accepts marked validation records only")
            metadata = dict((root.extra or {}).get("metadata", {}))
            metadata.pop("verification", None)
            scope_reason = exclusion_reason(
                {
                    "run_type": root.run_type,
                    "end_time": root.end_time,
                    "metadata": metadata,
                    "tags": [],
                    "feedback": [],
                }
            )
            if scope_reason:
                raise ValueError("Controlled record outside HTTP business-turn scope")
            reason = None
        if reason:
            excluded.append({"run_id": run_id, "reason": reason})
            continue
        own = [
            f
            for f in feedback
            if ((f.get("feedback_source") or {}).get("metadata") or {}).get("rule_id")
            == registration["rule_id"]
        ]
        value = latest_extraction(own)
        selected = max(own, key=lambda f: f.get("created_at") or "") if own else {}
        execution_id = selected.get("source_run_id") or (
            ((selected.get("feedback_source") or {}).get("metadata") or {})
            .get("__run", {})
            .get("run_id")
        )
        feedback_ids = [
            f.get("id")
            for f in own
            if execution_id
            and (
                f.get("source_run_id")
                or (
                    ((f.get("feedback_source") or {}).get("metadata") or {})
                    .get("__run", {})
                    .get("run_id")
                )
            )
            == execution_id
        ]
        records.append(
            {
                "run_id": run_id,
                "trace_url": client.get_run_url(run=root),
                "question": (
                    (getattr(root, "outputs", None) or {}).get("wattweave_monitoring_context") or {}
                ).get("question"),
                "answer": (
                    (getattr(root, "outputs", None) or {}).get("wattweave_monitoring_context") or {}
                ).get("answer"),
                "status": extraction_status(value),
                "extraction": value,
                "extraction_execution_id": execution_id,
                "extraction_feedback_ids": feedback_ids,
                "signals": [
                    {k: f.get(k) for k in ("key", "value", "comment")}
                    for f in feedback
                    if f["key"].startswith("online_")
                    and f["key"] not in FIELDS
                    or f["key"] == "user_rating"
                ],
            }
        )
    coverage = [
        {"case_id": e.metadata.get("case_id"), "user_goal": (e.outputs or {}).get("user_goal")}
        for e in client.list_examples(dataset_id="88ba5a6d-d704-5412-9f42-a679152848a0")
    ]
    return {
        "window_start": cohort["window_start"],
        "window_end": cohort["window_end"],
        "project_id": cohort["project_id"],
        "eligible_count": len(records),
        "records": records,
        "excluded_after_recheck": excluded,
        "case_coverage_reference": coverage,
        "source_kind": "controlled_validation"
        if controlled_validation
        else "human_dogfood"
        if cohort_kind == "human_dogfood"
        else "business_origin_unverified",
        "extraction_prompt_commit": registration["extraction"]["prompt_commit"],
    }


def aggregate(client, batch, registration, out):
    ready = [r for r in batch["records"] if r["status"] == "ready"]
    if batch["eligible_count"] != len(batch["records"]):
        raise ValueError("Cohort denominator mismatch")
    for row in ready:
        if extraction_status(row["extraction"]) != "ready":
            raise ValueError("Record readiness contradicts extraction")
    if len(ready) > 100:
        raise ValueError("Split into explicit batches of at most 100; no silent sampling")
    if not ready:
        report = {**batch, "status": "no_analyzable_records", "patterns": [], "model_calls": 0}
    else:
        model_input = {**batch, "records": ready}
        save(out / "model-input.json", model_input)
        value, execution_id = call_platform(
            client, registration["batch"], model_input, out / "raw-batch-result.json"
        )
        patterns = finalize_patterns(value, [r["run_id"] for r in ready], batch["eligible_count"])
        report = {
            **batch,
            "status": "pending_human_review",
            "patterns": patterns,
            "analyzed_count": len(ready),
            "model_calls": 1,
            "batch_prompt_commit": registration["batch"]["prompt_commit"],
            "batch_execution_id": execution_id,
            "counting_unit": "unique_root_turn_per_pattern",
            "patterns_may_overlap": True,
        }
    report["extraction_status_counts"] = dict(Counter(r["status"] for r in batch["records"]))
    save(out / "report.json", report)
    lines = [
        "# 使用模式与改进候选",
        "",
        "状态：" + report["status"],
        "来源：" + batch.get("source_kind", "unverified"),
        f"纳入 {batch['eligible_count']} 个回合；可分析 {len(ready)} 个。",
        "模式允许交叉；占比不相加，不代表任务成功率。所有发现待人工审核。",
        "",
    ]
    record_urls = {r["run_id"]: r.get("trace_url") for r in batch["records"]}
    for index, pattern in enumerate(report["patterns"], 1):
        lines += [
            f"## {index}. {pattern['title']}",
            "",
            pattern["description"],
            "",
            f"类型：{pattern['kind']}；涉及 {pattern['count']} 个回合。",
            "覆盖建议：" + pattern["coverage_suggestion"],
            "建议处理：" + pattern["suggested_action"],
            "代表记录："
            + ", ".join(
                "[" + rid + "](" + record_urls[rid] + ")" if record_urls.get(rid) else rid
                for rid in pattern["representative_run_ids"]
            ),
            "",
        ]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["collect", "aggregate"])
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--controlled-validation",
        action="store_true",
        help="Collect only marked validation records, never business usage",
    )
    args = parser.parse_args()
    if args.mode == "aggregate" and not args.execute:
        parser.error("Aggregation calls the platform model; explicitly pass --execute")
    if args.output.exists():
        parser.error("Use a new output directory; previous reports are immutable")
    registration = json.loads((ARTIFACTS / "registration.json").read_text())
    value = json.loads(args.input.read_text())
    args.output.mkdir(parents=True)
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        if args.mode == "collect":
            result = collect(
                client, value, registration, controlled_validation=args.controlled_validation
            )
            save(args.output / "batch-input.json", result)
            print(json.dumps({"eligible_count": result["eligible_count"]}))
        else:
            result = aggregate(client, value, registration, args.output)
            print(json.dumps({"status": result["status"], "patterns": len(result["patterns"])}))
    finally:
        client.close()


if __name__ == "__main__":
    main()
