"""Read-only collection of user sessions, native feedback and trace provenance."""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from langsmith import Client

from wattweave_energy_agent.config import Settings


def read_feedback(client, rid):
    return [
        {
            "id": str(f.id),
            "key": f.key,
            "score": f.score,
            "value": f.value,
            "comment": f.comment,
            "created_at": str(f.created_at),
            "source": f.feedback_source.model_dump(mode="json") if f.feedback_source else None,
        }
        for f in client.list_feedback(run_ids=[rid])
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--session-glob", default="round-1-U*.json")
    parser.add_argument("--expected-tasks", type=int, default=12)
    parser.add_argument("--refresh-feedback", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    client = Client(api_key=Settings().langsmith_api_key, timeout_ms=30000)
    cache_path = args.output / "turn-cache.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    previous_path = args.output / "platform-readback.json"
    if previous_path.exists():
        for task in json.loads(previous_path.read_text())["tasks"]:
            for item in task["turns"]:
                if item.get("run_id"):
                    cache.setdefault(item["run_id"], item)
    rows = []
    for path in sorted(args.sessions.glob(args.session_glob)):
        session = json.loads(path.read_text())
        (args.output / path.name).write_text(
            json.dumps(session, ensure_ascii=False, indent=2) + "\n"
        )
        turns = []
        for turn in session["turns"]:
            rid = (turn.get("trace") or {}).get("run_id")
            if not rid:
                turns.append({"status": turn.get("status"), "trace_available": False})
                continue
            cached = cache.get(rid)
            mandatory = {
                "online_evidence_consistency",
                "online_execution_exit",
                "online_boundary_risk",
                "online_root_error",
                "online_usage_status",
            }
            if cached and cached.get("completed"):
                present = {f["key"] for f in cached.get("feedback", [])}
                if mandatory <= present and not args.refresh_feedback:
                    turns.append(cached)
                    continue
                time.sleep(3)
                cached["feedback"] = read_feedback(client, rid)
                cached["feedback_observed_at"] = datetime.now(UTC).isoformat()
                turns.append(cached)
                cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n")
                continue
            time.sleep(3)
            run = client.read_run(rid)
            meta = (run.extra or {}).get("metadata", {})
            provenance = {
                k: meta.get(k)
                for k in (
                    "verification",
                    "simulation_campaign",
                    "simulation_clock",
                    "wattweave_traffic_source",
                    "wattweave_entrypoint",
                    "wattweave_trace_role",
                )
            }
            valid = (
                str(run.session_id) == "53b9ec86-3210-5e21-a3f7-891e67891f92"
                and run.parent_run_id is None
                and provenance["verification"] == "user_simulation"
                and provenance["simulation_campaign"] == "six-month-v1"
            )
            feedback = read_feedback(client, rid)
            turns.append(
                {
                    "run_id": rid,
                    "trace_url": (
                        "https://smith.langchain.com/o/880d7faf-bc7c-5544-a162-5cba54b55c76"
                        f"/projects/p/{run.session_id}/r/{rid}?poll=true"
                    ),
                    "completed": run.end_time is not None,
                    "error": run.error,
                    "provenance_valid": valid,
                    "provenance": provenance,
                    "feedback": feedback,
                    "feedback_observed_at": datetime.now(UTC).isoformat(),
                }
            )
            cache[rid] = turns[-1]
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n")
        rows.append(
            {
                "task_id": session["task_id"],
                "thread_id": session["thread_id"],
                "user_reported_status": session["status"],
                "turn_count": len(session["turns"]),
                "user_reported_reason": session.get("user_reported_reason"),
                "human_acceptance": "pending",
                "turns": turns,
            }
        )
    result = {
        "collected_at": datetime.now(UTC).isoformat(),
        "scope": "controlled_user_simulation",
        "tasks": rows,
        "expected_tasks": args.expected_tasks,
        "observed_tasks": len(rows),
        "note": "User self-report and native risk feedback are not human acceptance.",
    }
    (args.output / "platform-readback.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {"observed_tasks": len(rows), "turns": sum(r["turn_count"] for r in rows)},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
