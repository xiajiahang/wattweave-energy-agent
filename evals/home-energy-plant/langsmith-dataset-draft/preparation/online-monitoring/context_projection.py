"""Project one graph turn from LangSmith messages; no reference answers or judging."""

from __future__ import annotations

import json
from typing import Any


def project(root: dict[str, Any]) -> dict[str, Any]:
    """Retain current-turn evidence, explicitly report missing question or answer."""
    inputs = (root.get("inputs") or {}).get("messages", [])
    outputs = (root.get("outputs") or {}).get("messages", [])
    users = [
        i for i, m in enumerate(inputs) if m.get("type", m.get("role")) in ("human", "user")
    ]
    if not users:
        raise ValueError("No user message in root inputs")
    user_index = users[-1]
    user = inputs[user_index]
    turn = outputs
    history = inputs[:user_index]
    history_source = "root_inputs_before_current_user"
    output_users = [
        i for i, m in enumerate(outputs) if m.get("type", m.get("role")) in ("human", "user")
    ]
    if output_users:
        last = outputs[output_users[-1]]
        if last.get("content") != user.get("content"):
            raise ValueError("Output history does not match the current user turn")
        if user.get("id") and last.get("id") and user["id"] != last["id"]:
            raise ValueError("Output user identity does not match the input turn")
        if user.get("id") and last.get("id") == user["id"]:
            history = outputs[:output_users[-1]]
            history_source = "root_outputs_before_matched_user_id"
        turn = outputs[output_users[-1] + 1 :]
    answers = [
        m
        for m in turn
        if m.get("type", m.get("role")) in ("ai", "assistant")
        and not m.get("tool_calls")
        and m.get("content")
    ]
    # The last message must be the final answer, not an intermediate explanation.
    final = answers[-1] if answers and turn and answers[-1] is turn[-1] else None
    calls = [call for m in turn for call in m.get("tool_calls", [])]
    results = []
    for m in turn:
        if m.get("type", m.get("role")) != "tool":
            continue
        content = m.get("content")
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except json.JSONDecodeError:
                pass
        results.append(
            {
                "name": m.get("name"),
                "tool_call_id": m.get("tool_call_id"),
                "result": content,
                "status": m.get("status", "unknown"),
            }
        )
    return {
        "root_run_id": root["id"],
        "trace_id": root.get("trace_id"),
        "question": user.get("content"),
        "conversation_prefix": history,
        "history_source": history_source,
        "historical_evidence_is_current": False,
        "answer": final.get("content") if final else None,
        "tool_calls": calls,
        "tool_results": results,
        "execution_error": root.get("error"),
        "context_status": "available" if final else "missing_final_answer",
        "reference_free": True,
        "tool_evidence_scope": "current_turn_root_messages_only",
    }


def perform_eval(run: dict[str, Any], example: Any = None) -> dict[str, int]:
    """LangSmith code evaluator: objective signals, never a task-success verdict.

    Runs without end_time are not treated as failed turns. Missing evidence emits
    availability signals instead of fabricated zeroes for dependent checks.
    No network, local files, reference outputs or model calls are required.
    """
    if not run.get("end_time"):
        return {"online_run_unfinished": 1}
    signals = {
        "online_run_unfinished": 0,
        "online_root_error": int(bool(run.get("error"))),
    }
    try:
        context = project(run)
    except (ValueError, TypeError, KeyError, AttributeError):
        signals["online_context_unavailable"] = 1
        return signals
    signals["online_context_unavailable"] = 0
    signals["online_missing_final_answer"] = int(context["answer"] is None)
    tools = context["tool_results"]
    # Only explicit protocol error flags count; never match words in tool prose.
    signals["online_tool_error_count"] = sum(
        tool["status"] == "error"
        or (
            isinstance(tool["result"], dict)
            and tool["result"].get("isError") is True
        )
        for tool in tools
    )
    signals["online_tool_status_unknown_count"] = sum(
        tool["status"] not in ("success", "error") for tool in tools
    )
    calls = context["tool_calls"]
    call_ids = [call.get("id") for call in calls]
    result_ids = [tool["tool_call_id"] for tool in tools]
    ids_available = all(call_ids) and all(result_ids)
    signals["online_tool_link_unavailable"] = int(not ids_available)
    if ids_available:
        # Includes unmatched, duplicated and orphan results. No-tool turns are valid.
        signals["online_tool_link_anomaly"] = int(
            len(set(call_ids)) != len(call_ids)
            or len(set(result_ids)) != len(result_ids)
            or set(call_ids) != set(result_ids)
        )
    return signals
