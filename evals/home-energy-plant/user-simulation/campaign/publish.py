"""Publish batch-level outcome metrics as numeric LangSmith feedback, with evidence links."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from langsmith import Client

from wattweave_energy_agent.config import Settings

METRICS = (
    "agent_penetration",
    "task_success",
    "task_review_coverage",
    "answer_accuracy",
    "answer_review_coverage",
    "task_judge_response_coverage",
    "answer_judge_response_coverage",
    "user_resolution",
    "resolution_feedback_coverage",
    "suggestion_adoption",
    "suggestion_feedback_coverage",
    "http_request_success",
    "trace_coverage",
    "input_cache_ratio",
    "cache_counter_coverage",
    "tool_success",
)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--metrics", type=Path, required=True)
    a = p.parse_args()
    metrics = json.loads(a.metrics.read_text())
    c = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    name = "wattweave-online-outcome-metrics"
    try:
        project = c.read_project(project_name=name)
    except Exception as exc:
        from langsmith.utils import LangSmithNotFoundError

        if not isinstance(exc, LangSmithNotFoundError):
            raise
        project = c.create_project(name, description="用户模拟任务、质量、反馈与成本性能的批次汇总")
    agent_tag = "3cb8f2f8-b15d-5469-9202-735418bf4c3a"
    taggings = c.request_with_retries(
        "GET", "/workspaces/current/taggings", params={"tag_value_id": agent_tag}
    ).json()
    attached = {r["resource_id"] for tag in taggings for r in tag["resources"].get("projects", [])}
    if str(project.id) not in attached:
        c.request_with_retries(
            "POST",
            "/workspaces/current/taggings",
            json={
                "tag_value_id": agent_tag,
                "resource_type": "project",
                "resource_id": str(project.id),
            },
        )
    verify = c.request_with_retries(
        "GET", "/workspaces/current/taggings", params={"tag_value_id": agent_tag}
    ).json()
    assert any(
        r["resource_id"] == str(project.id)
        for tag in verify
        for r in tag["resources"].get("projects", [])
    )
    digest = hashlib.sha256(json.dumps(metrics, sort_keys=True).encode()).hexdigest()
    rid = uuid5(NAMESPACE_URL, f"wattweave-outcomes:{metrics['batch_id']}:{metrics['stage']}:{digest}")
    index_path = a.metrics.with_name("task-index.json")
    outputs = {
        **metrics,
        "task_index": json.loads(index_path.read_text()) if index_path.exists() else [],
    }
    now = datetime.now(UTC)
    from langsmith.utils import LangSmithNotFoundError

    try:
        c.read_run(rid)
    except LangSmithNotFoundError:
        c.create_run(
            (
                f"WATTWEAVE outcome campaign summary / {metrics['stage']} / "
                f"{metrics.get('status', 'in_progress')}"
            ),
            inputs={"batch_id": metrics["batch_id"], "stage": metrics["stage"]},
            run_type="chain",
            id=rid,
            project_name=name,
            start_time=now,
            end_time=now,
            outputs=outputs,
            extra={
                "metadata": {
                    "verification": "user_simulation",
                    "summary_only": True,
                    "snapshot_status": metrics.get("status", "in_progress"),
                }
            },
        )
    values = {k: metrics[k]["value"] for k in METRICS}
    values.update(
        business_model_cost_usd=metrics["business_model_cost_usd"],
        cost_per_successful_task_usd=metrics["cost_per_successful_task_usd"],
        http_p95_seconds=metrics["http_latency_seconds"]["p95"],
    )
    existing = {f.key: f for f in c.list_feedback(run_ids=[rid])}
    for key, value in values.items():
        if value is None:
            continue
        key = "campaign_" + key
        if key in existing:
            c.update_feedback(existing[key].id, score=value)
        else:
            c.create_feedback(
                rid,
                key=key,
                score=value,
                session_id=project.id,
                feedback_id=uuid5(NAMESPACE_URL, f"{rid}:{key}"),
                comment="批次聚合；原始任务、轮次及独立审核记录由批次产物追溯。",
            )
    receipt = {
        "project_id": str(project.id),
        "run_id": str(rid),
        "url": (
            "https://smith.langchain.com/o/880d7faf-bc7c-5544-a162-5cba54b55c76"
            f"/a/wattweave-energy-agent/projects/p/{project.id}/trace/{rid}/run/{rid}"
        ),
        "agent_tag_verified": True,
        "feedback": {f.key: f.score for f in c.list_feedback(run_ids=[rid])},
    }
    a.metrics.with_name("platform-summary.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))
    c.close()


if __name__ == "__main__":
    main()
