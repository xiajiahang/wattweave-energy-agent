"""Plant Tool definitions, live MCP Adapter, and schema mirrors.

``tools.plant`` keeps the seven evaluation stubs used by
``INTERCEPT_FIRST_TOOL_CALL``. ``tools.mcp_adapter`` builds the same seven
model-visible Tools for ``LIVE_MCP`` while injecting trusted Plant identity.
``tools.schemas`` mirrors canonical Plant schemas for evidence validation.
"""

from wattweave_energy_agent.tools.plant import (
    PLANT_TOOL_NAMES,
    PLANT_TOOLS,
    build_plant_tools,
)

__all__ = ["PLANT_TOOL_NAMES", "PLANT_TOOLS", "build_plant_tools"]
