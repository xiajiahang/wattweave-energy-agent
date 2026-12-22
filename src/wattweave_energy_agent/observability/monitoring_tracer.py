"""Add an evaluator envelope only to HTTP root trace exports, never agent state."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from langchain_core.messages import BaseMessage
from langchain_core.tracers.langchain import LangChainTracer
from langchain_core.tracers.schemas import Run

from wattweave_energy_agent.observability.monitoring_projection import project

logger = logging.getLogger(__name__)


def jsonable(value: Any) -> Any:
    if isinstance(value, BaseMessage):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def system_texts(inputs: Any) -> list[str]:
    """Read message positions only: user/tool payloads cannot introduce policy."""
    messages = inputs.get("messages", []) if isinstance(inputs, dict) else []
    texts: list[str] = []

    def visit(items: Any) -> None:
        if isinstance(items, list):
            for item in items:
                visit(item)
        elif isinstance(items, dict):
            content = None
            if items.get("type") in ("system", "SystemMessage") or items.get("role") == "system":
                content = items.get("content")
            elif items.get("type") == "constructor" and items.get("id", [])[-1:] == [
                "SystemMessage"
            ]:
                content = (items.get("kwargs") or {}).get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                texts.extend(
                    b["text"]
                    for b in content
                    if isinstance(b, dict) and isinstance(b.get("text"), str)
                )

    visit(jsonable(messages))
    return texts


def attach_context(run: Run) -> None:
    metadata = (run.extra or {}).get("metadata", {})
    if (
        run.parent_run_id is not None
        or run.run_type != "chain"
        or metadata.get("wattweave_entrypoint") != "http_chat"
        or metadata.get("wattweave_trace_role") != "conversation_turn"
    ):
        return
    try:
        context = project(
            {
                "id": str(run.id),
                "trace_id": str(run.trace_id or run.id),
                "inputs": jsonable(run.inputs),
                "outputs": jsonable(run.outputs),
                "error": run.error,
            }
        )
        policies: dict[str, list[str]] = {}
        pending = list(run.child_runs)
        while pending:
            child = pending.pop()
            pending.extend(child.child_runs)
            if child.run_type != "llm":
                continue
            for text in system_texts(child.inputs):
                if "WattWeave Energy Agent" in text and "Scope and Boundaries" in text:
                    sources = policies.setdefault(text, [])
                    if str(child.id) not in sources:
                        sources.append(str(child.id))
        policy = next(iter(policies)) if len(policies) == 1 else None
        context["applicable_constraints"] = {
            "status": "verified_trace_system_message" if policy else "unavailable",
            "system_message": policy,
            "source": "actual_model_run_inputs",
            "source_model_run_ids": policies[policy] if policy else [],
            "sha256": hashlib.sha256(policy.encode()).hexdigest() if policy else None,
            "no_policy_backfill": True,
        }
        context["projection_version"] = "1.1.0"
        # New export dictionary: the graph's returned state is never mutated.
        run.outputs = {**(run.outputs or {}), "wattweave_monitoring_context": context}
        run.extra = {
            **(run.extra or {}),
            "metadata": {**metadata, "wattweave_monitoring_context_version": "1.1.0"},
        }
    except Exception:  # noqa: BLE001
        # Missing envelope stays visible to monitoring; never break the user turn.
        logger.warning("Monitoring context unavailable")


class MonitoringLangChainTracer(LangChainTracer):
    """Use the standard tracer lifecycle and retain one trace tree per turn."""

    def _on_chain_end(self, run: Run) -> None:
        attach_context(run)
        super()._on_chain_end(run)

    def _on_chain_error(self, run: Run) -> None:
        attach_context(run)
        super()._on_chain_error(run)
