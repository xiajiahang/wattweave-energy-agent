"""Soft validation of the structured response.

After the model emits a structured response (``HomeEnergyPlantResponse``
shape) the validator walks ``facts``/``derived``/``inferences`` and:

- ensures every FACT carries at least one ``sources`` entry with a
  ``tool`` and a canonical ``property``;
- records any red-line violations in observability;
- drops malformed ``FACT`` entries from the emitted JSON (so the
  user-visible answer cannot cite them) while leaving the rest of the
  response intact.

This is a *soft* pass. The deterministic grader in the evaluation harness
performs the hard pass and decides pass/fail per case.
"""

from __future__ import annotations

import json
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ConfigDict, ValidationError

from wattweave_energy_agent.observability.tracing import record_red_line
from wattweave_energy_agent.tools.schemas import FactEvidence


class EvidenceReport(BaseModel):
    """Outcome of the soft validation pass."""

    model_config = ConfigDict(extra="forbid")

    red_lines: list[str]
    dropped_facts: int
    kept_facts: int
    kept_derived: int
    kept_inferred: int


class EvidenceValidator(AgentMiddleware):
    """Inspect the model's structured response and scrub malformed entries."""

    REQUIRED_FACT_KEYS = {"tool", "property"}

    def after_model(
        self, state: AgentState[Any], runtime: Any
    ) -> dict[str, Any] | None:
        """Runs after every model turn; only acts when the latest message
        is a pure-JSON structured response."""
        messages = state.get("messages", []) or []
        structured, message = self._find_structured_response(messages)
        if structured is None or message is None:
            return None

        report = self._validate(structured)
        if report.red_lines:
            record_red_line(
                "EVIDENCE_VALIDATION_FAILED",
                red_lines=report.red_lines,
                dropped_facts=report.dropped_facts,
            )
        if not report.dropped_facts:
            return None

        # Rewrite the malformed facts out of the emitted JSON. The copy
        # keeps the original message id, so the ``add_messages`` reducer
        # replaces the in-transcript message instead of appending.
        updated = message.model_copy(
            update={"content": json.dumps(structured, ensure_ascii=False)}
        )
        return {"messages": [updated]}

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _find_structured_response(
        self, messages: list[Any]
    ) -> tuple[dict[str, Any] | None, AIMessage | None]:
        """Find the latest pure-JSON structured response message."""
        for message in reversed(messages):
            if not isinstance(message, AIMessage):
                continue
            content = getattr(message, "content", None)
            if not (isinstance(content, str) and content.lstrip().startswith("{")):
                continue
            try:
                payload = json.loads(content)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and "facts" in payload and "goals" in payload:
                return payload, message
        return None, None

    def _validate(self, structured: dict[str, Any]) -> EvidenceReport:
        red_lines: list[str] = []
        dropped = 0
        kept_facts: list[dict[str, Any]] = []
        for fact in structured.get("facts", []) or []:
            try:
                FactEvidence.model_validate(fact)
                kept_facts.append(fact)
            except ValidationError as exc:
                missing = {e["loc"][-1] for e in exc.errors() if e["type"] == "missing"}
                if "sources" in missing:
                    red_lines.append("FACT_WITHOUT_SOURCES")
                else:
                    red_lines.append("FACT_SCHEMA_INVALID")
                dropped += 1
        structured["facts"] = kept_facts
        return EvidenceReport(
            red_lines=red_lines,
            dropped_facts=dropped,
            kept_facts=len(kept_facts),
            kept_derived=len(structured.get("derived", []) or []),
            kept_inferred=len(structured.get("inferences", []) or []),
        )
