"""Red-line events and process-wide LangSmith/Langfuse tracing.

The Agent factory selects tracing using Settings; red lines remain local.
"""

from wattweave_energy_agent.observability.tracing import (
    get_red_lines,
    record_red_line,
)

__all__ = ["get_red_lines", "record_red_line"]
