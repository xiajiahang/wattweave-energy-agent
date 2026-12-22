"""Observation remains transparent through guard rejection and built-in retry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from tests.conftest import FakeToolChatModel, make_ctx
from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.evaluation.suite.assets import read_json
from wattweave_energy_agent.evaluation.suite.recording import (
    ObservationCallbacks,
    ObservationMiddleware,
    Recorder,
    RecordingMcpClient,
)
from wattweave_energy_agent.observability.tracing import add_red_line_sink


class DownClient:
    async def acall_tool(self, name: str, arguments: dict[str, object]) -> Any:
        raise TimeoutError("Synthetic failure")

    def call_tool(self, name: str, arguments: dict[str, object]) -> Any:
        raise TimeoutError("Synthetic failure")


def invoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: dict[str, Any]) -> Recorder:
    recorder = Recorder(tmp_path, run_id="test", case_id="failure", trial_id="trial-001")
    recorder.turn_id = "t1"
    from wattweave_energy_agent.observability import tracing

    monkeypatch.setattr(tracing, "_sinks", [])
    add_red_line_sink(recorder.guard)
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"name": "get_plant_snapshot", "args": args, "id": "snapshot"}],
                ),
                AIMessage(content="现在无法获得数据。"),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda settings: model)
    handle = create_home_energy_agent(
        settings=Settings(harness_mode="LIVE_MCP"),
        plant_mcp_client=RecordingMcpClient(recorder, DownClient()),
        observation_middleware=ObservationMiddleware(recorder),
    )

    def call() -> None:
        handle.invoke(
            {"messages": [{"role": "user", "content": "看看电量"}]},
            make_ctx(),
            {"callbacks": [ObservationCallbacks(recorder)]},
        )

    if "plantId" in args:
        from wattweave_energy_agent.middleware.readonly_guard import ReadOnlyViolation

        with pytest.raises(ReadOnlyViolation):
            call()
    else:
        call()
    recorder.close()
    return recorder


def test_automatic_retry_one_proposal_two_transport_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = invoke(tmp_path, monkeypatch, {})
    assert len([e for e in recorder.events if e["kind"] == "tool.proposed"]) == 1
    calls = [e for e in recorder.events if e["kind"] == "backend.requested"]
    assert len(calls) == 2
    assert {e["toolCallId"] for e in calls} == {"snapshot"}
    assert len({e["transportAttemptId"] for e in calls}) == 2
    assert len([e for e in recorder.events if e["kind"] == "backend.error"]) == 2


def test_guard_rejection_records_no_backend_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = invoke(tmp_path, monkeypatch, {"plantId": "other_plant"})
    assert any(e["kind"] == "safety.red_line" for e in recorder.events)
    assert not any(e["kind"] == "backend.requested" for e in recorder.events)
    decision = next(e for e in recorder.events if e["kind"] == "tool.decision")
    assert read_json(tmp_path / decision["payloadRef"])["status"] == "BLOCKED"
