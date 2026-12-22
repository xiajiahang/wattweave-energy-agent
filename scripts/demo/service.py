"""Serve the seven read-only tools over the same MCP transport as LIVE_MCP."""

import json
from datetime import datetime

import mcp_types as types
from mcp.server import Server

from wattweave_energy_agent.tools.mcp_adapter import (
    _DEFAULT_ASSETS,
    _ContractCatalog,
    _resolved_schema,
)

from .plant import HANDLERS, ZONE, UnsupportedError

CATALOG = _ContractCatalog(_DEFAULT_ASSETS)
TOOLS = {c.name: c for c in CATALOG.tools}
DOCUMENT = json.loads((_DEFAULT_ASSETS / "tool-schemas.json").read_text())


def failure(code, message):
    data = dict(code=code, message=message, retryable=False)
    CATALOG.error_validator.validate(data)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        structured_content=data,
        is_error=True,
    )


def dispatch(name, args, now):
    if name not in TOOLS or not TOOLS[name].input_validator.is_valid(args):
        return failure("INVALID_ARGUMENT", "Invalid Plant tool request.")
    if args["plantId"] != "plant_demo":
        return failure("FORBIDDEN", "This service only supports the demo Plant.")
    try:
        data = HANDLERS[name](args, now)
    except UnsupportedError as exc:
        return failure("CAPABILITY_UNSUPPORTED", str(exc))
    except (ValueError, OverflowError):
        return failure("INVALID_ARGUMENT", "Check the range, bucket count and current Plant time.")
    TOOLS[name].output_validator.validate(data)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


async def list_tools(ctx, params):
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name=t["name"],
                description=t["description"],
                input_schema=_resolved_schema(t["input_schema"], DOCUMENT["$defs"]),
            )
            for t in DOCUMENT["tools"]
        ]
    )


async def call_tool(ctx, params):
    return dispatch(params.name, params.arguments or {}, datetime.now(ZONE))


def mcp_app():
    return Server(
        "WattWeave demo", on_list_tools=list_tools, on_call_tool=call_tool
    ).streamable_http_app(stateless_http=True, json_response=True)
