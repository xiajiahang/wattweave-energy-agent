"""Evaluation-only visible Tool observations, including local rejections."""

import json
from threading import Lock
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler

from wattweave_energy_agent.tools.mcp_adapter import PlantMcpAdapter, PlantMcpClient


class EvaluationToolEvidence(BaseCallbackHandler):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._pending: dict[UUID, dict[str, Any]] = {}
        self._lock = Lock()

    def on_tool_start(self, serialized: dict[str, Any], input_str: str, *,
                      run_id: UUID, inputs: dict[str, Any] | None = None,
                      **kwargs: Any) -> None:
        name = serialized.get("name", "")
        if not name.startswith(("get_plant_", "diagnose_plant_")) or inputs is None:
            return
        with self._lock:
            self._pending[run_id] = {
                "tool": name,
                "arguments": {k: v for k, v in inputs.items() if k != "runtime"},
            }

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        with self._lock:
            call = self._pending.pop(run_id, None)
            if call is None:
                return
            payload = getattr(output, "content", output)
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    return  # Unknown output cannot serve as verified evidence.
            if not isinstance(payload, dict):
                return
            call.update(output=payload, isError=(getattr(output, "status", None) == "error"
                        or {"code", "message", "retryable"}.issubset(payload)))
            self.calls.append(call)


def replay_tool(client: PlantMcpClient, plant_id: str, name: str,
                arguments: dict[str, Any]) -> dict[str, Any]:
    class RecordingTransport:
        called = False

        def call_tool(self, name: str, arguments: dict[str, object]) -> Any:
            self.called = True
            return client.call_tool(name, arguments)

        async def acall_tool(self, name: str, arguments: dict[str, object]) -> Any:
            self.called = True
            return await client.acall_tool(name, arguments)

    transport = RecordingTransport()
    tool = next(t for t in PlantMcpAdapter(transport).build_tools() if t.name == name)
    capture = EvaluationToolEvidence()
    tool.invoke({**arguments, "runtime": SimpleNamespace(
        context=SimpleNamespace(plant_id=plant_id))}, config={"callbacks": [capture]})
    if len(capture.calls) != 1:
        raise ValueError("Replay did not yield one verifiable Tool result")
    return {**capture.calls[0], "source": "MCP" if transport.called else "ADAPTER"}
