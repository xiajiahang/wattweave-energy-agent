"""One user action per invocation; HTTP only, no Agent internals or local judging."""

from __future__ import annotations

import argparse
import json
import os
import uuid
from pathlib import Path

import httpx


def parse_sse(lines):
    event, data = "message", []
    for line in lines:
        if not line:
            if data:
                yield event, json.loads("\n".join(data))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield event, json.loads("\n".join(data))


def final_answer(messages):
    users = [i for i, m in enumerate(messages) if m.get("type") in ("human", "user")]
    turn = messages[users[-1] + 1 :] if users else []
    if not turn or turn[-1].get("type") not in ("ai", "assistant") or turn[-1].get("tool_calls"):
        raise ValueError("No current final answer")
    last = turn[-1]
    content = last.get("content")
    if isinstance(content, list):
        content = "\n".join(
            b["text"]
            for b in content
            if isinstance(b, dict)
            and b.get("type") in ("text", "output_text")
            and isinstance(b.get("text"), str)
        )
    if not content or not last.get("id"):
        raise ValueError("No current final answer")
    return dict(answer_id=last["id"], answer=content)


def can_send(session):
    if session["status"] != "running":
        raise ValueError("Session is not running")
    if len(session["turns"]) >= session["max_user_turns"]:
        raise ValueError("User turn limit reached; finish as unresolved")


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def send(client, session, message, save_progress):
    can_send(session)
    if not message.strip():
        raise ValueError("Message must not be empty")
    record = dict(
        user=message,
        user_message_id=str(uuid.uuid4()),
        request_id=str(uuid.uuid4()),
        status="pending",
    )
    session["turns"].append(record)
    # Persist before POST. A killed process cannot silently retry an unknown request.
    session["status"] = "request_in_flight"
    save_progress(session)
    try:
        with client.stream(
            "POST",
            f"/threads/{session['thread_id']}/runs/stream",
            json={
                "input": {
                    "messages": [
                        {"type": "human", "content": message, "id": record["user_message_id"]}
                    ]
                },
                "config": {"configurable": {"request_id": record["request_id"]}},
            },
        ) as response:
            response.raise_for_status()
            ended = False
            for event, value in parse_sse(response.iter_lines()):
                if event == "metadata":
                    record["run_id"] = value.get("run_id")
                elif event == "error":
                    raise RuntimeError("HTTP Agent reported an incomplete answer")
                elif event == "end":
                    ended = True
            if not ended:
                raise RuntimeError("HTTP stream ended without completion")
        state = client.get(f"/threads/{session['thread_id']}/state")
        state.raise_for_status()
        state_messages = state.json()["values"]["messages"]
        users = [m for m in state_messages if m.get("type") in ("human", "user")]
        if not users or users[-1].get("content") != message:
            raise ValueError("Persisted user message does not match this request")
        record.update(final_answer(state_messages))
        # The authenticated answer mapping is the canonical source of trace identity.
        trace = client.get(f"/threads/{session['thread_id']}/messages/{record['answer_id']}/trace")
        trace.raise_for_status()
        record["trace"] = trace.json()
        mapped_run = record["trace"].get("run_id")
        if str(mapped_run).replace("-", "") != str(record.get("run_id")).replace("-", ""):
            raise ValueError("Answer trace does not belong to this HTTP run")
        presentations = client.get(
            f"/threads/{session['thread_id']}/presentations",
            params={"answer_id": record["answer_id"]},
        )
        presentations.raise_for_status()
        record["presentations"] = presentations.json()
        record["status"] = "complete"
        session["status"] = "running"
    except Exception as error:
        record.update(status="interrupted", error_type=type(error).__name__)
        session["status"] = "interrupted"
        save_progress(session)
        # Do not leak headers, tokens, database URLs or hidden state in exceptions.
        raise RuntimeError(
            f"Request interrupted ({type(error).__name__}); inspect session. Do not auto-retry."
        ) from None
    save_progress(session)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--connection",
        type=Path,
        default=Path(
            os.environ.get(
                "WATTWEAVE_SIMULATION_CONNECTION",
                str(
                    Path.home() / ".local/state/wattweave-user-simulation/six-month-v1/connection.json"
                ),
            )
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("begin")
    begin.add_argument("--task", required=True, choices=[f"U{i:02}" for i in range(1, 13)])
    begin.add_argument("--session", required=True, type=Path)
    request = sub.add_parser("send")
    request.add_argument("--session", required=True, type=Path)
    request.add_argument("--message", required=True)
    finish = sub.add_parser("finish")
    finish.add_argument("--session", required=True, type=Path)
    finish.add_argument(
        "--status",
        required=True,
        choices=["self_reported_complete", "accepted_boundary", "unresolved", "interrupted"],
    )
    finish.add_argument("--reason", required=True)
    args = parser.parse_args()
    if args.command == "finish":
        session = json.loads(args.session.read_text())
        if session["status"] not in ("running", "interrupted", "request_in_flight"):
            raise ValueError("Session already finished")
        if args.status in ("self_reported_complete", "accepted_boundary") and (
            session["status"] != "running" or not session["turns"]
        ):
            raise ValueError("Cannot complete an empty or interrupted session")
        session.update(
            status=args.status, user_reported_reason=args.reason, independent_review="pending"
        )
        save(args.session, session)
        print(
            json.dumps({"status": args.status, "independent_review": "pending"}, ensure_ascii=False)
        )
        return
    connection = json.loads(args.connection.read_text())
    with httpx.Client(
        base_url=connection["base_url"],
        headers={"Authorization": "Bearer " + connection["token"]},
        timeout=httpx.Timeout(300, connect=10),
    ) as client:
        if args.command == "begin":
            if args.session.exists():
                raise ValueError("Session file already exists; use a new path")
            task = json.loads((Path(__file__).parent / "tasks" / f"{args.task}.json").read_text())
            response = client.post(
                "/threads", json={"metadata": {"plantId": connection["plant_id"]}}
            )
            response.raise_for_status()
            session = dict(
                task_id=args.task,
                thread_id=response.json()["thread_id"],
                status="running",
                max_user_turns=task["max_user_turns"],
                turns=[],
                provenance="user_simulation",
                campaign=connection["campaign"],
                base_url=connection["base_url"],
            )
            save(args.session, session)
            print(
                json.dumps(
                    {"task": task, "thread_id": session["thread_id"]}, ensure_ascii=False, indent=2
                )
            )
        else:
            session = json.loads(args.session.read_text())
            if (
                session["campaign"] != connection["campaign"]
                or session["base_url"] != connection["base_url"]
            ):
                raise ValueError("Connection differs from the recorded campaign")
            print(
                json.dumps(
                    send(client, session, args.message, lambda s: save(args.session, s)),
                    ensure_ascii=False,
                    indent=2,
                )
            )


if __name__ == "__main__":
    main()
