"""Pure task/household metrics with explicit missingness and weighted token accounting."""

from __future__ import annotations

from datetime import datetime
from statistics import quantiles


def ratio(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def tool_failed(tool):
    output = (tool.get("outputs") or {}).get("output")
    return bool(tool.get("error")) or (isinstance(output, dict) and output.get("status") == "error")


def summarize(plan, sessions, reviews, traces, app_events=None):
    if len({s["task_id"] for s in sessions}) != len(sessions):
        raise ValueError("Duplicate task sessions")
    trace_map = {t["run_id"]: t for t in traces}
    if len(trace_map) != len(traces):
        raise ValueError("Duplicate trace records")
    started = [s for s in sessions if s.get("turns")]
    turns = [t for s in started for t in s["turns"]]
    active = {s["household_id"] for s in started}
    app_active = (
        {e["household_id"] for e in app_events if e.get("http_status") == 200}
        if app_events is not None
        else {u["household_id"] for u in plan["users"] if u["app_active"]}
    )
    if not active <= app_active:
        raise ValueError("Agent users missing app activation")
    by_task = {r["task_id"]: r for r in reviews}
    successful = [s for s in started if by_task.get(s["task_id"], {}).get("task_success") == "pass"]
    evaluated = [
        s for s in started if by_task.get(s["task_id"], {}).get("task_success") in ("pass", "fail")
    ]
    feedback = [
        s for s in started if s.get("status") in ("resolved", "unresolved", "accepted_boundary")
    ]
    suggestions = [item for s in started for item in s.get("suggestions", []) if item["executable"]]
    known_adoption = [item for item in suggestions if type(item.get("adopted")) is bool]
    expected_ids = [(t.get("trace") or {}).get("run_id") or t.get("run_id") for t in turns]
    observed = [trace_map[rid] for rid in expected_ids if rid in trace_map]
    if len(set(expected_ids)) != len(expected_ids):
        raise ValueError("A trace cannot count for multiple turns")
    latencies = [
        (
            datetime.fromisoformat(t["finished_at"]) - datetime.fromisoformat(t["started_at"])
        ).total_seconds()
        for t in turns
        if t.get("started_at") and t.get("finished_at")
    ]
    models = [m for t in observed for m in t.get("models", [])]
    cache_models = [
        m
        for m in models
        if m.get("cached_input_tokens") is not None and m.get("input_tokens") is not None
    ]
    reviewed_turns = [
        t
        for r in reviews
        for t in r.get("turns", [])
        if t.get("factual_accuracy") in ("pass", "fail")
    ]
    cost_complete = (
        len(observed) == len(turns)
        and bool(models)
        and all(m.get("cost_usd") is not None for m in models)
    )
    cost = sum(m["cost_usd"] for m in models) if cost_complete else None

    def grouped(field):
        groups = {}
        for label in sorted({t.get(field, "unspecified") for t in plan["tasks"]}):
            task_ids = {
                t.get("task_id") for t in plan["tasks"] if t.get(field, "unspecified") == label
            }
            selected = [s for s in started if s["task_id"] in task_ids]
            graded = [
                s
                for s in selected
                if by_task.get(s["task_id"], {}).get("task_success") in ("pass", "fail")
            ]
            answer_rows = [
                t
                for r in reviews
                if r["task_id"] in task_ids
                for t in r.get("turns", [])
                if t.get("factual_accuracy") in ("pass", "fail")
            ]
            groups[label] = {
                "planned_tasks": len(task_ids),
                "started_tasks": len(selected),
                "task_success": ratio(
                    sum(
                        by_task.get(s["task_id"], {}).get("task_success") == "pass"
                        for s in selected
                    ),
                    len(selected),
                ),
                "task_review_coverage": ratio(len(graded), len(selected)),
                "answer_accuracy": ratio(
                    sum(t["factual_accuracy"] == "pass" for t in answer_rows), len(answer_rows)
                ),
            }
        return groups

    return {
        "batch_id": plan["batch_id"],
        "stage": plan["stage"],
        "execution_concurrency": plan.get("workers", 2),
        "quality_source": "independent_platform_task_and_turn_judges",
        "scenario_metrics": grouped("scenario"),
        "path_metrics": grouped("path"),
        "status": "complete"
        if len(started) == len(plan["tasks"])
        and all(
            s.get("status") in ("resolved", "unresolved", "accepted_boundary", "interrupted")
            for s in started
        )
        else "in_progress",
        "model_calls": len(models),
        "input_tokens": sum(m["input_tokens"] for m in models)
        if all(m.get("input_tokens") is not None for m in models)
        else None,
        "output_tokens": sum(m["output_tokens"] for m in models)
        if all(m.get("output_tokens") is not None for m in models)
        else None,
        "planned_tasks": len(plan["tasks"]),
        "simulation_invalid_task_ids": [
            r["task_id"] for r in reviews if r.get("simulation_validity") == "fail"
        ],
        "started_tasks": len(started),
        "user_turns": len(turns),
        "agent_penetration": ratio(len(active), len(app_active)),
        "task_success": ratio(len(successful), len(started)),
        "task_review_coverage": ratio(len(evaluated), len(started)),
        "task_judge_response_coverage": ratio(
            sum(bool(r.get("judge_run_id")) for r in reviews), len(started)
        ),
        "answer_judge_response_coverage": ratio(
            sum(bool(t.get("judge_run_id")) for r in reviews for t in r.get("turns", [])),
            sum(t.get("status") == "complete" for t in turns),
        ),
        "answer_unscored_count": sum(
            t.get("factual_accuracy") == "unscored"
            for r in reviews for t in r.get("turns", [])
        ),
        "answer_accuracy": ratio(
            sum(t["factual_accuracy"] == "pass" for t in reviewed_turns), len(reviewed_turns)
        ),
        "answer_not_applicable_count": sum(
            t.get("factual_accuracy") == "not_applicable"
            for r in reviews
            for t in r.get("turns", [])
        ),
        "answer_review_coverage": ratio(
            sum(
                t.get("factual_accuracy") in ("pass", "fail", "not_applicable")
                for r in reviews
                for t in r.get("turns", [])
            ),
            sum(t.get("status") == "complete" for t in turns),
        ),
        "user_resolution": ratio(sum(s["status"] == "resolved" for s in feedback), len(feedback)),
        "resolution_feedback_coverage": ratio(len(feedback), len(started)),
        "suggestion_adoption": ratio(
            sum(s.get("adopted") is True for s in suggestions), len(suggestions)
        ),
        "suggestion_feedback_coverage": ratio(len(known_adoption), len(suggestions)),
        "http_request_success": ratio(
            sum(t.get("status") == "complete" for t in turns), len(turns)
        ),
        "http_latency_seconds": {
            "n": len(latencies),
            "p50": quantiles(latencies, n=100, method="inclusive")[49]
            if len(latencies) > 1
            else next(iter(latencies), None),
            "p95": quantiles(latencies, n=100, method="inclusive")[94]
            if len(latencies) > 1
            else next(iter(latencies), None),
        },
        "trace_coverage": ratio(len(observed), len(turns)),
        "input_cache_ratio": ratio(
            sum(m["cached_input_tokens"] for m in cache_models),
            sum(m["input_tokens"] for m in cache_models),
        ),
        "cache_counter_coverage": ratio(len(cache_models), len(models)),
        "cost_scope": "business_llm_trace_cost_only",
        "business_model_cost_usd": cost,
        "business_input_cost_usd": sum(m["input_cost_usd"] for m in models)
        if cost_complete and all(m.get("input_cost_usd") is not None for m in models)
        else None,
        "business_output_cost_usd": sum(m["output_cost_usd"] for m in models)
        if cost_complete and all(m.get("output_cost_usd") is not None for m in models)
        else None,
        "cost_per_successful_task_usd": cost / len(successful)
        if cost is not None and successful
        else None,
        "missing_cost_model_calls": sum(m.get("cost_usd") is None for m in models),
        "tool_success": ratio(
            sum(not tool_failed(t) for r in observed for t in r.get("tools", [])),
            sum(len(r.get("tools", [])) for r in observed),
        ),
        "unreviewed_task_ids": [s["task_id"] for s in started if s not in evaluated],
    }
