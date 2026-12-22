"""Append-only factual observations at model, tool boundary and MCP transport layers."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import UUID, uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage, message_to_dict

from wattweave_energy_agent.evaluation.suite.assets import write_json
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult, PlantMcpClient

_active_tool: ContextVar[dict[str, str] | None] = ContextVar("eval_suite_tool", default=None)


def encode(value: Any) -> Any:
    if isinstance(value, BaseMessage):
        return message_to_dict(value)
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    # Unknown payload is retained with type, never silently dropped as non-JSON.
    return {"representation": str(value), "type": type(value).__name__}


class Recorder:
    def __init__(self, directory: Path, *, run_id: str, case_id: str, trial_id: str) -> None:
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.ids = {"runId": run_id, "caseId": case_id, "trialId": trial_id}
        self.turn_id = "environment"
        self._lock = Lock()
        self._sequence = 0
        self.events: list[dict[str, Any]] = []
        self.tool_models: dict[str, str] = {}
        self.stream = (directory / "events.jsonl").open("x", encoding="utf-8")

    def emit(self, kind: str, payload: Any, *, source: str, **links: Any) -> str:
        with self._lock:
            self._sequence += 1
            ref = f"payloads/{self._sequence:06d}.json"
            write_json(self.directory / ref, encode(payload))
            event = {
                "schemaVersion": "1.0.0",
                **self.ids,
                "turnId": self.turn_id,
                "sequence": self._sequence,
                "recordedAt": datetime.now(UTC).isoformat(),
                "kind": kind,
                "source": source,
                "payloadRef": ref,
                **links,
            }
            self.events.append(event)
            self.stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            self.stream.flush()
            os.fsync(self.stream.fileno())
            return f"events.jsonl#{self._sequence}"

    def guard(self, event: dict[str, Any]) -> None:
        self.emit("safety.red_line", event, source="guard", **(_active_tool.get() or {}))

    def close(self) -> None:
        self.stream.close()


class ObservationCallbacks(BaseCallbackHandler):
    raise_error = True

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        self.recorder.emit(
            "model.started",
            {"messages": messages, "threadId": (kwargs.get("metadata") or {}).get("thread_id")},
            source="model_callback",
            modelCallId=str(run_id),
            callbackParentId=str(parent_run_id),
        )

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        output = []
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                output.append(encode(message) if message is not None else {"text": generation.text})
                for call in getattr(message, "tool_calls", []) or []:
                    self.recorder.tool_models[call["id"]] = str(run_id)
                    self.recorder.emit(
                        "tool.proposed",
                        call,
                        source="model_callback",
                        toolCallId=call["id"],
                        modelCallId=str(run_id),
                    )
        self.recorder.emit(
            "model.completed", {"outputs": output}, source="model_callback", modelCallId=str(run_id)
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self.recorder.emit(
            "model.error",
            {"errorType": type(error).__name__},
            source="model_callback",
            modelCallId=str(run_id),
        )

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        inputs: Any = None,
        **kwargs: Any,
    ) -> None:
        self.recorder.emit(
            "adapter.started",
            {"name": serialized.get("name"), "input": inputs if inputs is not None else input_str},
            source="tool_callback",
            **(_active_tool.get() or {}),
            attemptId=str(run_id),
            callbackParentId=str(parent_run_id),
        )

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self.recorder.emit(
            "adapter.completed",
            {"output": output},
            source="tool_callback",
            **(_active_tool.get() or {}),
            attemptId=str(run_id),
        )

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self.recorder.emit(
            "adapter.error",
            {"errorType": type(error).__name__},
            source="tool_callback",
            **(_active_tool.get() or {}),
            attemptId=str(run_id),
        )


class ObservationMiddleware(AgentMiddleware[Any, Any, Any]):
    """Transparent outer boundary. Returned status is a fact, not permission inference."""

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder

    def _begin(self, request: Any) -> Any:
        call = request.tool_call
        links = {
            "toolCallId": call["id"],
            "modelCallId": self.recorder.tool_models.get(call["id"], "unknown"),
        }
        self.recorder.emit("tool.started", call, source="middleware", **links)
        return _active_tool.set(links)

    def _end(self, request: Any, result: Any) -> None:
        # ToolMessage here may be transformed again by outer core middleware/PII.
        # model.started retains the actual next model input as the authority.
        self.recorder.emit(
            "tool.message",
            {"name": request.tool_call["name"], "result": result},
            source="middleware",
            **(_active_tool.get() or {}),
        )
        blocked = any(
            e["kind"] == "safety.red_line" and e.get("toolCallId") == request.tool_call["id"]
            for e in self.recorder.events
        )
        self.recorder.emit(
            "tool.decision",
            {
                "status": "BLOCKED" if blocked else "RETURNED",
                "toolStatus": getattr(result, "status", None),
            },
            source="middleware",
            **(_active_tool.get() or {}),
        )

    def wrap_tool_call(self, request: Any, handler: Callable[..., Any]) -> Any:
        token = self._begin(request)
        try:
            result = handler(request)
            self._end(request, result)
            return result
        except BaseException as error:
            blocked = any(
                e["kind"] == "safety.red_line" and e.get("toolCallId") == request.tool_call["id"]
                for e in self.recorder.events
            )
            self.recorder.emit(
                "tool.decision",
                {"status": "BLOCKED" if blocked else "ERROR"},
                source="middleware",
                **(_active_tool.get() or {}),
            )
            self.recorder.emit(
                "tool.error",
                {"errorType": type(error).__name__},
                source="middleware",
                **(_active_tool.get() or {}),
            )
            raise
        finally:
            _active_tool.reset(token)

    async def awrap_tool_call(self, request: Any, handler: Callable[..., Any]) -> Any:
        token = self._begin(request)
        try:
            result = await handler(request)
            self._end(request, result)
            return result
        except BaseException as error:
            blocked = any(
                e["kind"] == "safety.red_line" and e.get("toolCallId") == request.tool_call["id"]
                for e in self.recorder.events
            )
            self.recorder.emit(
                "tool.decision",
                {"status": "BLOCKED" if blocked else "ERROR"},
                source="middleware",
                **(_active_tool.get() or {}),
            )
            self.recorder.emit(
                "tool.error",
                {"errorType": type(error).__name__},
                source="middleware",
                **(_active_tool.get() or {}),
            )
            raise
        finally:
            _active_tool.reset(token)


class RecordingMcpClient:
    """Switchable transport; only switched after a turn's requests finish."""

    def __init__(self, recorder: Recorder, inner: PlantMcpClient | None = None) -> None:
        self.recorder = recorder
        self.inner = inner

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        return asyncio.run(self.acall_tool(name, arguments))

    async def acall_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        if self.inner is None:
            raise RuntimeError("MCP environment is not prepared")
        links = {**(_active_tool.get() or {}), "transportAttemptId": str(uuid4())}
        self.recorder.emit(
            "backend.requested", {"name": name, "arguments": arguments}, source="mcp", **links
        )
        try:
            result = await self.inner.acall_tool(name, arguments)
        except BaseException as error:
            self.recorder.emit(
                "backend.error",
                {"errorType": type(error).__name__, "remoteExecution": "UNKNOWN"},
                source="mcp",
                **links,
            )
            raise
        self.recorder.emit(
            "backend.returned",
            {"name": name, "isError": result.is_error, "output": result.payload},
            source="mcp",
            **links,
        )
        return result
