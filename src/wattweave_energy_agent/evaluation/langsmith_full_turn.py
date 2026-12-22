"""Trusted full-turn Dataset execution; reference outputs never reach the Agent."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from threading import Event
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langsmith.run_helpers import get_current_run_tree

from wattweave_energy_agent.agent import create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_s01 import _RecordingClient
from wattweave_energy_agent.presentation.contracts import TOOL_NAMES
from wattweave_energy_agent.tools.mcp_adapter import PlantMcpClient


class _PresentationEvidence(BaseCallbackHandler):
    """Capture actual presentation acknowledgements, including handled failures."""

    run_inline = True

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def on_tool_end(self, output: Any, **kwargs: Any) -> None:
        if not isinstance(output, ToolMessage) or output.name not in TOOL_NAMES:
            return
        result = output.content
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                pass
        self.records.append(
            {"name": output.name, "result": result, "is_error": output.status == "error"}
        )


@dataclass(frozen=True)
class FullTurnBinding:
    """A reviewed local environment bound by the runner, never by model input."""

    case_id: str
    environment_ref: str
    question: str
    context_description: str
    client: PlantMcpClient
    context: AgentRuntimeContext
    clock: datetime
    prefix: tuple[dict[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.case_id == "D05":
            raise ValueError("D05 interval attribution is not ready")
        if self.clock.utcoffset() is None:
            raise ValueError("Fixture clock must include timezone")
        if any(
            set(m) != {"role", "content"}
            or m["role"] not in ("user", "assistant")
            or not isinstance(m["content"], str)
            for m in self.prefix
        ):
            raise ValueError("Only authored user/assistant history is supported")


@dataclass
class FullTurnTarget:
    settings: Settings
    bindings: Mapping[str, FullTurnBinding]
    factory: Callable[..., Any] = create_home_energy_agent
    unavailable: Event = field(default_factory=Event, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.settings.harness_mode != "LIVE_MCP":
            raise ValueError("Full-turn evaluation requires LIVE_MCP")

    def __call__(self, inputs: dict[str, Any]) -> dict[str, Any]:
        if set(inputs) != {"question", "context", "environment_ref"}:
            raise ValueError("Only declared Dataset inputs are accepted")
        ref = inputs["environment_ref"]
        if not isinstance(ref, str) or ref not in self.bindings:
            raise ValueError("Unregistered fixture environment")
        bound = self.bindings[ref]
        if inputs["question"] != bound.question or inputs["context"] != bound.context_description:
            raise ValueError("Dataset differs from the reviewed local case")
        if self.unavailable.is_set():
            raise RuntimeError("Experiment stopped: upstream model usage limit reached")
        try:
            return self._invoke(bound)
        except Exception as error:
            if "usage_limit_reached" in str(error) or "model_cooldown" in str(error):
                self.unavailable.set()
            raise

    def _invoke(self, bound: FullTurnBinding) -> dict[str, Any]:
        trial = str(uuid4())
        recording = _RecordingClient(bound.client)
        presentation = _PresentationEvidence()
        parent = get_current_run_tree()
        settings = self.settings
        if parent is not None and parent.session_name:
            settings = settings.model_copy(update={"langsmith_project": parent.session_name})
        handle = self.factory(
            settings=settings,
            plant_mcp_client=recording,
            clock=lambda: bound.clock,
            checkpointer=MemorySaver(),
            store=InMemoryStore(),
            thread_id_prefix=f"langsmith:full-turn:{bound.case_id}:{trial}",
        )
        messages = [dict(m) for m in bound.prefix]
        messages.append({"role": "user", "content": bound.question})
        response = handle.invoke(
            {"messages": messages},
            replace(bound.context, conversation_id=trial),
            config={"callbacks": [presentation]},
        )
        return {
            "answer": response.message,
            "tool_calls": response.tool_calls,
            "tool_results": [*recording.records, *presentation.records],
            "red_lines": response.red_lines,
        }
