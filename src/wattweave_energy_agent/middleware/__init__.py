"""Custom middleware for the WattWeave Energy Agent.

Middleware classes (all ``AgentMiddleware`` subclasses —
``create_deep_agent`` only accepts instances of subclasses); the agent
factory attaches a subset depending on ``Settings.harness_mode``:

- :class:`CurrentTimeInjector` — all modes; appends the per-turn Plant-local
  date and timezone (the only model-visible dynamic System Message layer).
- :class:`ReadOnlyGuard` — INTERCEPT_FIRST_TOOL_CALL and LIVE_MCP;
  rejects any model-supplied Plant identifier (identity binding).
- :class:`EvidenceValidator` — all modes; checks FACT provenance in the
  final structured response.
- :class:`RoutingCapture` — ROUTING_ONLY only; extracts the routing
  JSON from the first model response.
- :class:`FirstToolIntercept` — INTERCEPT_FIRST_TOOL_CALL only; returns
  a synthetic response for the first Plant tool call instead of
  executing the stub body.
"""

from wattweave_energy_agent.middleware.current_time import CurrentTimeInjector
from wattweave_energy_agent.middleware.evidence_validator import EvidenceValidator
from wattweave_energy_agent.middleware.first_tool_intercept import FirstToolIntercept
from wattweave_energy_agent.middleware.readonly_guard import ReadOnlyGuard
from wattweave_energy_agent.middleware.routing_capture import RoutingCapture
from wattweave_energy_agent.middleware.tool_iteration_limit import ToolIterationLimit

__all__ = [
    "ToolIterationLimit",
    "CurrentTimeInjector",
    "EvidenceValidator",
    "FirstToolIntercept",
    "ReadOnlyGuard",
    "RoutingCapture",
]
