"""Routing capture — extract the routing JSON from the first model response.

Active only in ``ROUTING_ONLY`` mode. After the model emits its first
AIMessage, this middleware scans the content for a JSON object that
looks like the routing decision:

    {"domainStatus": "...", "intent": "...", "diagnosticScenario": ...}

If found, the routing JSON is recorded in the red-line buffer (code
``ROUTING_CAPTURED``) and exposed via :attr:`RoutingCapture.captured`
for the evaluator. The agent graph is allowed to continue — the
captured routing is the authoritative artifact the evaluator scores.

If the first response does not contain a recognizable routing JSON,
no red-line is emitted; the evaluator inspects the message log directly.
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage

from wattweave_energy_agent.observability.tracing import record_red_line
from wattweave_energy_agent.routing import parse_routing_decision

# Match a flat JSON object (the routing decision is always flat).
_JSON_OBJECT_RE = re.compile(r"\{[^{}]*\}")


def _text_of(message: Any) -> str:
    """Best-effort plain-text view of a message's content."""
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


class RoutingCapture(AgentMiddleware):
    """Records the routing decision from the first model response."""

    def __init__(self) -> None:
        super().__init__()
        self._captured: dict[str, Any] | None = None

    @property
    def captured(self) -> dict[str, Any] | None:
        """The routing JSON captured so far (``None`` if not yet seen)."""
        return self._captured

    def reset(self) -> None:
        """Start a fresh capture scope for the next evaluation case."""

        self._captured = None

    def extract(self, text: str) -> dict[str, Any] | None:
        """Try to parse a routing JSON object from ``text``.

        Returns the parsed dict when it exactly satisfies the Step-1 intent
        contract; otherwise ``None``.
        """
        if not text:
            return None
        for match in _JSON_OBJECT_RE.finditer(text):
            candidate = match.group(0)
            try:
                obj = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            validated = parse_routing_decision(obj)
            if validated is not None:
                return validated
        return None

    def scan_messages(self, messages: list[Any]) -> dict[str, Any] | None:
        """Scan a message log for the first AIMessage containing a routing JSON."""
        for message in messages:
            if not isinstance(message, AIMessage):
                continue
            obj = self.extract(_text_of(message))
            if obj is not None:
                return obj
        return None

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        """Sync hook — inspect the model response after it returns."""
        response = handler(request)
        self._record(response)
        return response

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        """Async hook — same capture for ``ainvoke``."""
        response = await handler(request)
        self._record(response)
        return response

    def _record(self, response: Any) -> None:
        if self._captured is not None:
            return
        obj = self._extract_from_response(response)
        if obj is not None:
            self._captured = obj
            record_red_line("ROUTING_CAPTURED", routing=obj)

    def _extract_from_response(self, response: Any) -> dict[str, Any] | None:
        """Handle a bare ``AIMessage`` and the ``ModelResponse`` wrapper.

        ``ModelResponse`` (langchain agents middleware) exposes ``.result``
        — the model's message (or message list) — plus
        ``.structured_response`` when a response format is configured.
        """
        result = getattr(response, "result", None)
        if result is not None:
            messages = result if isinstance(result, list) else [result]
            obj = self.scan_messages(messages)
            if obj is not None:
                return obj
        structured = getattr(response, "structured_response", None)
        if isinstance(structured, dict):
            validated = parse_routing_decision(structured)
            if validated is not None:
                return validated
        if isinstance(response, AIMessage):
            return self.extract(_text_of(response))
        return self.scan_messages(getattr(response, "messages", None) or [])
