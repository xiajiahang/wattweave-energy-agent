"""Agent-visible Plant errors and bounded retry across the MCP Tool wrapper."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from langchain.agents.middleware import ToolRetryMiddleware

from tests.conftest import make_ctx
from wattweave_energy_agent.tools.mcp_adapter import (
    McpCallResult,
    PlantMcpAdapter,
    TransientPlantToolError,
)


class SequenceClient:
    def __init__(self, results: list[McpCallResult]) -> None:
        self.results = iter(results)
        self.calls = 0

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        self.calls += 1
        return next(self.results)

    async def acall_tool(
        self, name: str, arguments: dict[str, object]
    ) -> McpCallResult:
        return self.call_tool(name, arguments)


def _tool(client: SequenceClient, tmp_path: Path) -> Any:
    """Load the current contract from an isolated test copy."""
    source = Path(__file__).resolve().parents[1] / "shared/home-energy/assets"
    (tmp_path / "canonical-plant-schema.json").write_bytes(
        (source / "canonical-plant-schema.json").read_bytes()
    )
    contract = json.loads((source / "tool-schemas.json").read_text(encoding="utf-8"))
    (tmp_path / "tool-schemas.json").write_text(
        json.dumps(contract), encoding="utf-8"
    )
    return next(
        tool
        for tool in PlantMcpAdapter(client, assets_directory=tmp_path).build_tools()
        if tool.name == "get_plant_context"
    )


def _execute(tool: Any) -> Any:
    middleware = ToolRetryMiddleware(
        tools=[tool.name],
        max_retries=1,
        retry_on=(TransientPlantToolError,),
        on_failure=lambda exc: str(exc),
        initial_delay=0,
        jitter=False,
    )
    runtime = SimpleNamespace(context=make_ctx())
    request = SimpleNamespace(
        tool=tool, tool_call={"name": tool.name, "id": "call-1", "args": {}}
    )
    return middleware.wrap_tool_call(
        request, lambda _: tool.invoke({"runtime": runtime})
    )


def test_transient_failure_is_retried_before_model_receives_result(
    tmp_path: Path,
) -> None:
    error = {
        "code": "TRANSIENT_FAILURE",
        "message": "Temporarily unavailable",
        "retryable": True,
        "retryAfterSeconds": 3,
    }
    profile = {
        "name": "Home",
        "timezone": "Asia/Shanghai",
        "currency": "CNY",
        "systemSpecs": {
            "pvCapacityKw": 5,
            "essPowerKw": 3,
            "batteryCapacityKwh": 10,
        },
    }
    client = SequenceClient(
        [McpCallResult(error, True), McpCallResult(profile, False)]
    )

    assert _execute(_tool(client, tmp_path)) == profile
    assert client.calls == 2


def test_nontransient_error_is_not_retried_and_hides_retry_fields(
    tmp_path: Path,
) -> None:
    error = {
        "code": "DATA_UNAVAILABLE",
        "message": "No snapshot available",
        "retryable": False,
        "retryAfterSeconds": None,
    }
    client = SequenceClient([McpCallResult(error, True)])

    visible = json.loads(_execute(_tool(client, tmp_path)))
    assert visible == {"code": error["code"], "message": error["message"]}
    assert client.calls == 1


def test_exhausted_transient_retry_hides_retry_fields(tmp_path: Path) -> None:
    error = {
        "code": "TRANSIENT_FAILURE",
        "message": "Temporarily unavailable",
        "retryable": True,
        "retryAfterSeconds": 3,
    }
    client = SequenceClient([McpCallResult(error, True)] * 2)

    visible = json.loads(_execute(_tool(client, tmp_path)).content)
    assert visible == {"code": error["code"], "message": error["message"]}
    assert client.calls == 2
