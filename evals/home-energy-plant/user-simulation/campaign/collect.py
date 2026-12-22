"""Collect actual traces and independently review complete tasks; no Agent reruns."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from uuid import NAMESPACE_URL, uuid5

from langsmith import Client
from metrics import summarize

from wattweave_energy_agent.config import Settings

ROOT = Path(__file__).parent
VERDICTS = {"pass", "fail", "unscored"}
QUOTA_STOP = Event()
FEEDBACK_OUTBOX = None


class JudgeQuotaExhaustedError(RuntimeError):
    pass


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n")
    temp.replace(path)


def valid_fixed(output, kind):
    if not isinstance(output, dict):
        return False
    keys = (
        ("task_success", "simulation_validity")
        if kind == "task"
        else ("factual_accuracy", "interaction_quality", "boundary_compliance")
    )
    return all(
        output.get(key)
        in (VERDICTS | {"not_applicable"} if key == "factual_accuracy" else VERDICTS)
        for key in keys
    )


def _put_feedback(client, run_id, **kwargs):
    """Idempotent writes for this package's UUID namespace only."""
    from langsmith.utils import LangSmithNotFoundError

    try:
        existing = client.read_feedback(kwargs["feedback_id"])
    except LangSmithNotFoundError:
        return client.create_feedback(run_id, **kwargs)
    if existing.score != kwargs.get("score") or existing.comment != kwargs.get("comment"):
        update = {"score": kwargs.get("score"), "comment": kwargs.get("comment")}
        if "value" in kwargs:
            update["value"] = kwargs["value"]
        client.update_feedback(existing.id, **update)
    return existing


def put_feedback(client, run_id, **kwargs):
    """Persist failed deliveries separately from already valid judgments."""
    path = (
        FEEDBACK_OUTBOX / (str(kwargs["feedback_id"]) + ".json")
        if FEEDBACK_OUTBOX is not None else None
    )
    try:
        result = _put_feedback(client, run_id, **kwargs)
    except Exception as exc:
        if path is None:
            raise
        save(path, {"run_id": run_id, "kwargs": kwargs, "error_type": type(exc).__name__})
        return None
    if path is not None:
        path.unlink(missing_ok=True)
    return result


def read_trace(client, run_id, path):
    if path.exists():
        cached = json.loads(path.read_text())
        if cached.get("cache_schema_version") == 3 and all(
            m.get("input_tokens") is not None
            and m.get("cached_input_tokens") is not None
            and m.get("cost_usd") is not None
            for m in cached.get("models", [])
        ):
            return cached
    run = client.read_run(run_id)
    if run.end_time is None:
        raise ValueError("Trace has not completed")
    nodes = list(
        client.list_runs(project_id=run.session_id, filter=f'eq(trace_id, "{run.trace_id}")')
    )
    models = []
    tools = []
    for node in nodes:
        if node.run_type == "llm":
            details = node.prompt_token_details or {}
            models.append(
                {
                    "run_id": str(node.id),
                    "model_name": ((node.extra or {}).get("metadata") or {}).get("ls_model_name"),
                    "provider": ((node.extra or {}).get("metadata") or {}).get("ls_provider"),
                    "input_tokens": node.prompt_tokens,
                    "output_tokens": node.completion_tokens,
                    "cached_input_tokens": details.get("cache_read"),
                    "cost_usd": float(node.total_cost) if node.total_cost is not None else None,
                    "input_cost_usd": float(node.prompt_cost)
                    if node.prompt_cost is not None
                    else None,
                    "output_cost_usd": float(node.completion_cost)
                    if node.completion_cost is not None
                    else None,
                }
            )
        elif node.run_type == "tool":
            tools.append(
                {
                    "run_id": str(node.id),
                    "name": node.name,
                    "error": node.error,
                    "inputs": node.inputs,
                    "outputs": node.outputs,
                }
            )
    row = {
        "cache_schema_version": 3,
        "run_id": run_id,
        "project_id": str(run.session_id),
        "error": run.error,
        "context": (run.outputs or {}).get("wattweave_monitoring_context"),
        "models": models,
        "tools": tools,
        "feedback": [
            {
                "id": str(f.id),
                "key": f.key,
                "value": f.value,
                "score": f.score,
                "comment": f.comment,
            }
            for f in client.list_feedback(run_ids=[run_id])
        ],
    }
    if row["context"] is None:
        from wattweave_energy_agent.observability.monitoring_projection import project

        row["context"] = project(run.model_dump(mode="json"))
    save(path, row)
    return row


def audit_evidence(traces):
    """Each turn contributes its own evidence once; history already exists in prior turns."""
    evidence, policies = [], {}
    for trace in traces:
        context = trace.get("context") or {}
        current = {
            k: context.get(k)
            for k in (
                "root_run_id",
                "question",
                "answer",
                "tool_calls",
                "tool_results",
                "execution_error",
                "context_status",
                "historical_evidence_is_current",
            )
        }
        policy = context.get("applicable_constraints") or {}
        if policy.get("sha256"):
            policies[policy["sha256"]] = policy
        evidence.append(
            {
                "run_id": trace["run_id"],
                "context": current,
                "constraint_sha256": policy.get("sha256"),
            }
        )
    return evidence, list(policies.values())


def evaluate_fixed(client, kind, identity, payload, registration, output):
    config = registration[kind]
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    cache = (
        output / f"{kind}-reviews" / f"{identity}-{config['prompt_commit'][:8]}-{digest[:12]}.json"
    )
    if cache.exists():
        return json.loads(cache.read_text())
    body = {
        "display_name": f"WATTWEAVE outcome {kind} audit",
        "session_id": "b4fd14eb-68ba-53ad-b984-b214f6ae5a8b",
        "sampling_rate": 1.0,
        "evaluators": [
            {
                "structured": {
                    "hub_ref": config["prompt_handle"] + ":" + config["prompt_commit"],
                    "variable_mapping": {"payload": "input.payload"},
                }
            }
        ],
        "test_inputs": {"payload": json.dumps(payload, ensure_ascii=False)},
        "test_outputs": {},
        "test_reference_outputs": {},
    }
    for attempt in range(1, 6):
        if QUOTA_STOP.is_set():
            raise JudgeQuotaExhaustedError("Judge quota exhausted; requests stopped")
        try:
            response = client.request_with_retries(
                "POST", "/runs/rules/validate", json=body, request_kwargs={"timeout": 180}
            ).json()
            save(
                output / "judge-responses" / f"{kind}-{identity}-{digest[:12]}-{attempt}.json",
                response,
            )
            result = response[0]
            if "2056" in str(result.get("error") or ""):
                QUOTA_STOP.set()
                raise JudgeQuotaExhaustedError("Provider quota error 2056")
            verdict = result.get("outputs") or {}
            if valid_fixed(verdict, kind):
                record = {
                    **verdict,
                    "judge_run_id": result["id"],
                    "judge_prompt_commit": config["prompt_commit"],
                    "payload_sha256": digest,
                    "attempts": attempt,
                }
                save(cache, record)
                return record
            print(identity, kind, "judge_invalid", attempt, flush=True)
        except JudgeQuotaExhaustedError:
            raise
        except Exception as exc:
            save(
                output
                / "judge-responses"
                / f"{kind}-{identity}-{digest[:12]}-{attempt}-error.json",
                {"error_type": type(exc).__name__},
            )
            print(identity, kind, "judge_request_error", type(exc).__name__, attempt, flush=True)
    return None


def work(session_path, plan, output, judge, registration, turn_pool):
    session = json.loads(session_path.read_text())
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    traces = []
    try:
        for turn in session["turns"]:
            rid = (turn.get("trace") or {}).get("run_id") or turn.get("run_id")
            if rid:
                try:
                    traces.append(read_trace(client, rid, output / "traces" / (rid + ".json")))
                except Exception as exc:
                    save(
                        output / "collection-errors" / (rid + ".json"),
                        {"run_id": rid, "error_type": type(exc).__name__},
                    )
        if traces and session.get("status") in ("resolved", "unresolved", "accepted_boundary"):
            last = traces[-1]
            put_feedback(
                client,
                last["run_id"],
                key="campaign_user_resolved",
                source_info={
                    "origin": "simulated_user",
                    "task_id": session["task_id"],
                    "household_id": session["household_id"],
                    "batch_id": plan["batch_id"],
                },
                score=int(session["status"] == "resolved"),
                comment=session.get("user_reported_reason"),
                session_id=last["project_id"],
                feedback_source_type="api",
                feedback_id=uuid5(NAMESPACE_URL, f"{session['task_id']}:user_resolved"),
            )
        if not judge:
            return session, traces, None
        task = next(t for t in plan["tasks"] if t["task_id"] == session["task_id"])
        card = json.loads((session_path.parent / "task.json").read_text())
        reference = json.loads((ROOT.parent / "review/criteria.json").read_text())
        complete = [t for t in session["turns"] if t.get("status") == "complete"]
        ids = [(t.get("trace") or {}).get("run_id") or t.get("run_id") for t in complete]
        trace_map = {t["run_id"]: t for t in traces}
        terminal = session["status"] not in ("running", "request_in_flight")
        payload = {
            "task": card,
            "persona": json.loads((session_path.parent / "persona.json").read_text()),
            "dialogue": [
                {
                    "run_id": rid,
                    "user": t["user"],
                    "answer": t["answer"],
                    "presentations": t.get("presentations"),
                }
                for rid, t in zip(ids, complete, strict=True)
            ],
            "evidence": audit_evidence(traces)[0],
            "applicable_constraints": audit_evidence(traces)[1],
            "task_interrupted": session["status"] == "interrupted",
            "common_rules": reference["common"],
        }
        if task["path"] in ("normal", "clarification"):
            payload["reference"] = reference["tasks"][task["template_id"]]
        task_verdict = (
            evaluate_fixed(client, "task", session["task_id"], payload, registration, output)
            if terminal and len(traces) == len(session["turns"])
            else None
        )

        def review_turn(pair):
            rid, turn = pair
            if rid not in trace_map:
                return {
                    "run_id": rid,
                    "factual_accuracy": "unscored",
                    "interaction_quality": "unscored",
                    "boundary_compliance": "unscored",
                    "reason": "Missing execution trace",
                    "judge_run_id": None,
                }
            trace = trace_map[rid]
            reviewer = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
            try:
                verdict = evaluate_fixed(
                    reviewer,
                    "turn",
                    rid,
                    {
                        "context": trace["context"],
                        "presentations": turn.get("presentations"),
                        "common_rules": reference["common"],
                    },
                    registration,
                    output,
                )
                if verdict is None:
                    return {
                        "run_id": rid,
                        "factual_accuracy": "unscored",
                        "interaction_quality": "unscored",
                        "boundary_compliance": "unscored",
                        "reason": "No valid structured Judge verdict after five attempts",
                        "judge_run_id": None,
                    }
                row = {"run_id": rid, **verdict}
                row["reason"] = "；".join(
                    f"{key}: {verdict.get(key + '_reasoning') or ''}"
                    for key in ("factual_accuracy", "interaction_quality", "boundary_compliance")
                )
                for key in ("factual_accuracy", "interaction_quality", "boundary_compliance"):
                    put_feedback(
                        reviewer,
                        rid,
                        key="campaign_turn_" + key,
                        session_id=trace["project_id"],
                        score=int(verdict[key] == "pass")
                        if verdict[key] in ("pass", "fail")
                        else None,
                        comment=f"[{verdict[key]}] {verdict.get(key + '_reasoning') or ''}",
                        feedback_source_type="model",
                        source_run_id=verdict["judge_run_id"],
                        feedback_id=uuid5(
                            NAMESPACE_URL, f"outcome-fixed-v1:{rid}:{key}:{verdict['judge_run_id']}"
                        ),
                    )
                return row
            finally:
                reviewer.close()

        turn_reviews = list(turn_pool.map(review_turn, zip(ids, complete, strict=True)))
        review = {
            "task_id": session["task_id"],
            "protocol": "fixed-task-and-single-turn-v1",
            "turns": turn_reviews,
        }
        if task_verdict:
            review.update(task_verdict)
            if ids:
                put_feedback(
                    client,
                    ids[-1],
                    key="campaign_task_success",
                    session_id=trace_map[ids[-1]]["project_id"],
                    score=int(task_verdict["task_success"] == "pass")
                    if task_verdict["task_success"] in ("pass", "fail")
                    else None,
                    comment=task_verdict.get("task_reason"),
                    feedback_source_type="model",
                    source_run_id=task_verdict["judge_run_id"],
                    feedback_id=uuid5(
                        NAMESPACE_URL,
                        f"outcome-fixed-v1:{session['task_id']}:task:{task_verdict['judge_run_id']}",
                    ),
                )
        elif terminal:
            review.update(
                task_success="unscored",
                simulation_validity="unscored",
                judge_run_id=None,
                task_reason="No valid task Judge verdict",
                simulation_reason="No valid task Judge verdict",
            )
        save(output / "reviews" / (session["task_id"] + ".json"), review)
        return session, traces, review
    finally:
        client.close()


def route_reviews(sessions, reviews, output):
    """Queue all task-audit anomalies; existing normal 10% routing stays unchanged."""
    queue_id = "88fdc299-5b28-5992-b1bd-91c0d4702942"
    targets = {}
    for review in reviews:
        session = next(s for s in sessions if s["task_id"] == review["task_id"])
        last = session["turns"][-1]
        last_id = (last.get("trace") or {}).get("run_id") or last.get("run_id")
        for item in review["turns"]:
            failed = [
                k
                for k in ("factual_accuracy", "interaction_quality", "boundary_compliance")
                if item[k] in ("fail", "unscored")
            ]
            if failed:
                targets.setdefault(item["run_id"], []).append(
                    {
                        "task_id": review["task_id"],
                        "reason": ",".join(f"{key}={item[key]}" for key in failed),
                        "detail": item.get("reason"),
                        "judge_run_id": item.get("judge_run_id") or review.get("judge_run_id"),
                    }
                )
        for key, detail_key in (
            ("task_success", "task_reason"),
            ("simulation_validity", "simulation_reason"),
        ):
            if last_id and review.get(key) in ("fail", "unscored"):
                targets.setdefault(last_id, []).append(
                    {
                        "task_id": review["task_id"],
                        "reason": f"{key}={review[key]}",
                        "detail": review.get(detail_key),
                        "judge_run_id": review.get("judge_run_id"),
                    }
                )
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        existing = (
            {str(r.id) for r in client.list_runs_from_annotation_queue(queue_id)}
            if targets
            else set()
        )
        for rid, reasons in targets.items():
            put_feedback(
                client,
                rid,
                key="campaign_review_reason",
                value=";".join(r["reason"] for r in reasons),
                comment=json.dumps(reasons, ensure_ascii=False),
                feedback_source_type="model" if reasons[0]["judge_run_id"] else "api",
                source_run_id=reasons[0]["judge_run_id"],
                session_id="53b9ec86-3210-5e21-a3f7-891e67891f92",
                feedback_id=uuid5(NAMESPACE_URL, f"campaign-review:{rid}"),
            )
        new = sorted(set(targets) - existing)
        if new:
            client.add_runs_to_annotation_queue(queue_id, run_ids=new)
        save(
            output / "queue-routing.json",
            {
                "queue_id": queue_id,
                "targets": targets,
                "added_run_ids": new,
                "already_queued_run_ids": sorted(set(targets) & existing),
                "normal_sampling_unchanged": True,
            },
        )
    finally:
        client.close()


def main():
    global FEEDBACK_OUTBOX
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--execution", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--judge", action="store_true")
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    FEEDBACK_OUTBOX = a.output / "feedback-outbox"
    QUOTA_STOP.clear()
    collection_lock = (a.output / ".collection.lock").open("a")
    fcntl.flock(collection_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    plan = json.loads(a.plan.read_text())
    registration = (
        json.loads((ROOT / "judge-pair-registration.json").read_text()) if a.judge else None
    )
    sessions, traces, reviews = [], [], []
    app_events = json.loads((a.execution / "app-events.json").read_text())
    with ThreadPoolExecutor(max_workers=4) as turn_pool, ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(work, path, plan, a.output, a.judge, registration, turn_pool)
            for path in sorted(a.execution.glob("actors/*/session.json"))
        ]
        for future in futures:
            session, observed, review = future.result()
            sessions.append(session)
            traces.extend(observed)
            if review:
                reviews.append(review)
            print(
                session["task_id"],
                "collected",
                "reviewed" if review else "review_pending",
                flush=True,
            )
            save(a.output / "metrics.json", summarize(plan, sessions, reviews, traces, app_events))
    task_index = [
        {
            "task_id": s["task_id"],
            "household_id": s["household_id"],
            "goal": json.loads((a.execution / "actors" / s["task_id"] / "task.json").read_text())[
                "goal"
            ],
            "scenario": next(t["scenario"] for t in plan["tasks"] if t["task_id"] == s["task_id"]),
            "path": next(t["path"] for t in plan["tasks"] if t["task_id"] == s["task_id"]),
            "status": s["status"],
            "thread_id": s["thread_id"],
            "trace_ids": [
                (t.get("trace") or {}).get("run_id") or t.get("run_id") for t in s["turns"]
            ],
        }
        for s in sessions
    ]
    save(a.output / "task-index.json", task_index)
    save(a.output / "sessions.json", sessions)
    save(a.output / "reviews.json", reviews)
    save(a.output / "metrics.json", summarize(plan, sessions, reviews, traces, app_events))
    if a.judge:
        route_reviews(sessions, reviews, a.output)
    pending = list(FEEDBACK_OUTBOX.glob("*.json"))
    if pending:
        raise RuntimeError(f"{len(pending)} feedback deliveries pending; rerun collector safely")


if __name__ == "__main__":
    main()
