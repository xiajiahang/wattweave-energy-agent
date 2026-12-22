"""WattWeave Energy Agent — read-only household energy assistant.

Built on DeepAgents with resident domain guidance, shared knowledge and
on-demand analysis/advice Skills. A single read-only agent supports three
evaluation modes and LIVE_MCP execution.

Public API:
    - :func:`create_home_energy_agent` — build the configured agent.
    - :class:`AgentHandle` — agent + invoke helper + capture handles.
    - :class:`AgentRuntimeContext` — gateway-supplied runtime context.
    - :class:`Settings` — runtime configuration.
"""

from wattweave_energy_agent.agent import AgentHandle, AgentResponse, create_home_energy_agent
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext

__version__ = "0.2.0"

__all__ = [
    "AgentHandle",
    "AgentResponse",
    "AgentRuntimeContext",
    "Settings",
    "create_home_energy_agent",
]
