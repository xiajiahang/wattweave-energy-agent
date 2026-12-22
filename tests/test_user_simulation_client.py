"""Simulator sees final user-visible text, never tool evidence or prior-turn answers."""

import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).parents[1] / "evals/home-energy-plant/user-simulation/actor/http_client.py"


def module():
    spec = importlib.util.spec_from_file_location("simulation_client", PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_sse_multiline_and_errors():
    m = module()
    events = list(
        m.parse_sse(
            [
                "event: metadata",
                'data: {"run_id":',
                'data: "abc"}',
                "",
                "event: end",
                "data: {}",
                "",
            ]
        )
    )
    assert events == [("metadata", {"run_id": "abc"}), ("end", {})]


def test_only_current_final_answer_is_visible():
    m = module()
    messages = [
        {"type": "human", "content": "old"},
        {"type": "ai", "content": "old answer", "id": "old"},
        {"type": "human", "content": "new"},
        {"type": "ai", "content": "planning", "tool_calls": [{}]},
        {"type": "tool", "content": "secret facts"},
        {"type": "ai", "content": "final", "id": "a"},
    ]
    assert m.final_answer(messages) == {"answer_id": "a", "answer": "final"}
    with pytest.raises(ValueError, match="final answer"):
        m.final_answer(messages[:-1])
    with pytest.raises(ValueError, match="final answer"):
        m.final_answer(messages[:3])


def test_bounded_stops_and_incomplete_session():
    m = module()
    with pytest.raises(ValueError, match="limit"):
        m.can_send({"status": "running", "turns": [{}] * 8, "max_user_turns": 8})
    with pytest.raises(ValueError, match="running"):
        m.can_send({"status": "interrupted", "turns": [], "max_user_turns": 8})
    assert m.can_send({"status": "running", "turns": [], "max_user_turns": 8}) is None


def test_http_round_trip_records_visible_answer_and_trace_only():
    import httpx

    m = module()
    seen = []

    def handle(request):
        seen.append(request)
        if request.url.path.endswith("/runs/stream"):
            return httpx.Response(
                200, text='event: metadata\ndata: {"run_id":"root"}\n\nevent: end\ndata: {}\n\n'
            )
        if request.url.path.endswith("/state"):
            return httpx.Response(
                200,
                json={
                    "values": {
                        "messages": [
                            {"type": "human", "content": "hello"},
                            {"type": "tool", "content": "hidden evidence"},
                            {"type": "ai", "content": "visible answer", "id": "a1"},
                        ]
                    }
                },
            )
        if request.url.path.endswith("/trace"):
            return httpx.Response(
                200, json={"run_id": "root", "trace_url": "https://example.test/root"}
            )
        return httpx.Response(200, json=[])

    session = {"status": "running", "turns": [], "max_user_turns": 8, "thread_id": "t1"}
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        result = m.send(client, session, "hello", lambda _: None)
    assert result["answer"] == "visible answer"
    assert result["trace"]["run_id"] == "root"
    assert "hidden evidence" not in str(result)
    assert len([r for r in seen if r.method == "POST"]) == 1
    assert session["status"] == "running"


def test_http_failure_is_saved_and_never_retried():
    import httpx

    m = module()
    requests = []
    snapshots = []

    def handle(request):
        requests.append(request)
        return httpx.Response(503, text="private diagnostic")

    session = {"status": "running", "turns": [], "max_user_turns": 8, "thread_id": "t1"}
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match="do not auto-retry|Do not auto-retry"):
            m.send(client, session, "hello", lambda s: snapshots.append(s["status"]))
    assert len(requests) == 1
    assert snapshots == ["request_in_flight", "interrupted"]
    assert session["status"] == "interrupted"
