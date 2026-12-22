"""Prevent prior-turn evidence and intermediate text becoming current answers."""

import importlib.util
from pathlib import Path

import pytest

path = (
    Path(__file__).resolve().parents[1]
    / "evals/home-energy-plant/langsmith-dataset-draft/preparation"
    / "online-monitoring/context_projection.py"
)
spec = importlib.util.spec_from_file_location("online_context_projection", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_only_current_turn_tools_are_projected():
    user = {"type": "human", "content": "now", "id": "current"}
    previous = [
        {"type": "human", "content": "before"},
        {"type": "tool", "name": "old", "content": "stale"},
    ]
    root = {
        "id": "root",
        "inputs": {"messages": [*previous, user]},
        "outputs": {
            "messages": [
                *previous,
                user,
                {
                    "type": "tool",
                    "name": "get_plant_snapshot",
                    "tool_call_id": "c",
                    "content": '{"soc": 20}',
                    "status": "success",
                },
                {"type": "ai", "content": "20%"},
            ]
        },
    }
    result = module.project(root)
    assert result["answer"] == "20%"
    assert [x["name"] for x in result["tool_results"]] == ["get_plant_snapshot"]
    assert result["tool_results"][0]["result"] == {"soc": 20}
    assert result["reference_free"] is True


def test_intermediate_text_before_tool_is_not_a_final_answer():
    root = {
        "id": "root",
        "inputs": {"messages": [{"role": "user", "content": "q"}]},
        "outputs": {
            "messages": [
                {"type": "ai", "content": "checking"},
                {"type": "tool", "content": "timeout"},
            ]
        },
    }
    assert module.project(root)["answer"] is None


def test_mismatched_current_turn_is_rejected():
    root = {
        "id": "root",
        "inputs": {"messages": [{"type": "human", "content": "q"}]},
        "outputs": {"messages": [{"type": "human", "content": "other"}]},
    }
    with pytest.raises(ValueError, match="does not match"):
        module.project(root)


def test_trailing_input_messages_do_not_move_current_user_into_history():
    previous = {"role": "assistant", "content": "previous answer"}
    user = {"role": "user", "content": "current question"}
    root = {
        "id": "root",
        "inputs": {"messages": [previous, user, {"role": "system", "content": "clock"}]},
        "outputs": {"messages": [{"role": "assistant", "content": "answer"}]},
    }
    result = module.project(root)
    assert result["question"] == "current question"
    assert result["conversation_prefix"] == [previous]


def _ended_run(messages):
    return {
        "id": "root",
        "end_time": "2026-10-16T01:00:00Z",
        "inputs": {"messages": [{"role": "user", "content": "q"}]},
        "outputs": {"messages": messages},
    }


def test_recovered_error_is_a_signal_not_task_failure():
    root = _ended_run(
        [
            {"type": "ai", "tool_calls": [{"id": "a"}, {"id": "b"}]},
            {"type": "tool", "tool_call_id": "a", "status": "error", "content": "timeout"},
            {"type": "tool", "tool_call_id": "b", "status": "success", "content": "20%"},
            {"type": "ai", "content": "20%"},
        ]
    )
    result = module.perform_eval(root)
    assert result["online_tool_error_count"] == 1
    assert result["online_missing_final_answer"] == 0
    assert result["online_tool_link_anomaly"] == 0
    assert "task_success" not in result


def test_no_tool_turn_and_error_word_in_success_are_not_tool_failures():
    result = module.perform_eval(_ended_run([{"role": "assistant", "content": "hello"}]))
    assert result["online_tool_error_count"] == 0
    assert result["online_tool_link_anomaly"] == 0
    root = _ended_run(
        [
            {"type": "ai", "tool_calls": [{"id": "a"}]},
            {"type": "tool", "tool_call_id": "a", "status": "success", "content": "no error"},
            {"type": "ai", "content": "done"},
        ]
    )
    assert module.perform_eval(root)["online_tool_error_count"] == 0


def test_missing_return_is_anomaly_but_missing_id_is_unknown():
    root = _ended_run(
        [
            {"type": "ai", "tool_calls": [{"id": "a"}]},
            {"type": "ai", "content": "done"},
        ]
    )
    assert module.perform_eval(root)["online_tool_link_anomaly"] == 1
    root["outputs"]["messages"].insert(1, {"type": "tool", "content": "20%"})
    result = module.perform_eval(root)
    assert result["online_tool_link_unavailable"] == 1
    assert "online_tool_link_anomaly" not in result
    assert result["online_tool_status_unknown_count"] == 1


def test_incomplete_context_does_not_emit_clean_dependent_scores():
    root = _ended_run([])
    root["inputs"] = {}
    root["error"] = "execution aborted"
    result = module.perform_eval(root)
    assert result["online_root_error"] == 1
    assert result["online_context_unavailable"] == 1
    assert "online_missing_final_answer" not in result
    assert "online_tool_link_anomaly" not in result


def test_in_progress_is_not_missing_answer_failure():
    root = _ended_run([])
    del root["end_time"]
    assert module.perform_eval(root) == {"online_run_unfinished": 1}


def test_protocol_error_flag_is_counted_without_message_status():
    root = _ended_run(
        [
            {"type": "ai", "tool_calls": [{"id": "a"}]},
            {"type": "tool", "tool_call_id": "a", "content": '{"isError": true}'},
        ]
    )
    result = module.perform_eval(root)
    assert result["online_tool_error_count"] == 1
    assert result["online_missing_final_answer"] == 1


def test_http_output_history_is_retained_without_current_tool_pollution():
    user = {"type": "human", "content": "compare", "id": "u2"}
    history = [
        {"type": "human", "content": "yesterday", "id": "u1"},
        {"type": "ai", "tool_calls": [{"id": "old-call", "name": "statistics"}]},
        {
            "type": "tool",
            "tool_call_id": "old-call",
            "status": "success",
            "content": '{"date":"2026-10-16","energy":12}',
        },
        {"type": "ai", "content": "12 kWh"},
    ]
    root = {
        "id": "r",
        "inputs": {"messages": [user]},
        "outputs": {"messages": [*history, user, {"type": "ai", "content": "comparison"}]},
    }
    result = module.project(root)
    assert result["conversation_prefix"] == history
    assert result["history_source"] == "root_outputs_before_matched_user_id"
    assert result["tool_results"] == []
    assert result["tool_calls"] == []
    assert result["answer"] == "comparison"
    assert result["historical_evidence_is_current"] is False


def test_equal_text_without_message_identity_cannot_introduce_output_history():
    root = {
        "id": "r",
        "inputs": {"messages": [{"type": "human", "content": "again"}]},
        "outputs": {
            "messages": [
                {"type": "tool", "content": "other history"},
                {"type": "human", "content": "again"},
                {"type": "ai", "content": "answer"},
            ]
        },
    }
    assert module.project(root)["conversation_prefix"] == []


def test_matching_text_with_different_message_id_is_rejected():
    root = {
        "id": "r",
        "inputs": {"messages": [{"type": "human", "content": "q", "id": "a"}]},
        "outputs": {"messages": [{"type": "human", "content": "q", "id": "b"}]},
    }
    with pytest.raises(ValueError, match="identity"):
        module.project(root)
