"""Campaign client: reuse HTTP transport, add task identity and outcome feedback."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx

# Copied alongside the transport into an isolated actor directory by the runner.
spec = importlib.util.spec_from_file_location("transport", Path(__file__).with_name("transport.py"))
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


def now():
    return datetime.now(UTC).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("begin")
    send = sub.add_parser("send")
    send.add_argument("--message", required=True)
    finish = sub.add_parser("finish")
    finish.add_argument(
        "--status",
        choices=["resolved", "unresolved", "accepted_boundary", "interrupted"],
        required=True,
    )
    finish.add_argument("--reason", required=True)
    finish.add_argument(
        "--suggestions",
        default="[]",
        help="JSON list: {answer_id, text, executable, adopted, reason}",
    )
    a = p.parse_args()
    path = Path("session.json")
    task = json.loads(Path("task.json").read_text())
    if a.command == "finish":
        s = json.loads(path.read_text())
        if s["status"] not in ("running", "interrupted", "request_in_flight"):
            raise ValueError("Session already finished")
        if a.status in ("resolved", "accepted_boundary") and (
            s["status"] != "running" or not s["turns"]
        ):
            raise ValueError("Cannot resolve an empty or interrupted session")
        suggestions = json.loads(a.suggestions)
        if not isinstance(suggestions, list):
            raise ValueError("suggestions must be a list")
        answer_ids = {r.get("answer_id") for r in s["turns"]}
        for i, item in enumerate(suggestions):
            if item.get("answer_id") not in answer_ids or not item.get("text"):
                raise ValueError("Suggestion must reference an observed answer")
            if type(item.get("executable")) is not bool or item.get("adopted") not in (
                True,
                False,
                None,
            ):
                raise ValueError("Explicit executable and adoption fields required")
            item["suggestion_id"] = f"{s['task_id']}-S{i + 1:02}"
        s.update(
            status=a.status,
            user_reported_reason=a.reason,
            suggestions=suggestions,
            finished_at=now(),
        )
        transport.save(path, s)
        print(json.dumps({"status": s["status"]}, ensure_ascii=False))
        return
    connection = json.loads(Path(os.environ["WATTWEAVE_CAMPAIGN_CONNECTION"]).read_text())
    with httpx.Client(
        base_url=connection["base_url"],
        headers={"Authorization": "Bearer " + connection["token"]},
        trust_env=False,
        timeout=httpx.Timeout(300, connect=10),
    ) as c:
        if a.command == "begin":
            if path.exists():
                raise ValueError("Session already exists")
            r = c.post("/threads", json={"metadata": {"plantId": connection["plant_id"]}})
            r.raise_for_status()
            s = {
                "task_id": task["task_id"],
                "household_id": task["household_id"],
                "batch_id": task["batch_id"],
                "stage": task["stage"],
                "thread_id": r.json()["thread_id"],
                "started_at": now(),
                "status": "running",
                "max_user_turns": 8,
                "turns": [],
            }
            transport.save(path, s)
            print(json.dumps({"thread_id": s["thread_id"]}))
        else:
            s = json.loads(path.read_text())
            started = now()
            r = transport.send(c, s, a.message, lambda x: transport.save(path, x))
            r.update(started_at=started, finished_at=now())
            transport.save(path, s)
            print(
                json.dumps(
                    {k: r[k] for k in ("answer_id", "answer", "presentations")}, ensure_ascii=False
                )
            )


if __name__ == "__main__":
    main()
