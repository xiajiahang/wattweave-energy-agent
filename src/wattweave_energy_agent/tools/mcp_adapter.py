"""Contract-pinned LangChain Tools backed by the Plant MCP service."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
from jsonschema import Draft202012Validator, FormatChecker
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from mcp import Client
from referencing import Registry, Resource

from wattweave_energy_agent.context import AgentRuntimeContext

_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_ASSETS = _REPOSITORY_ROOT / "shared" / "home-energy" / "assets"
_CANONICAL_SCHEMA = "canonical-plant-schema.json"
_TOOL_SCHEMAS = "tool-schemas.json"


@dataclass(frozen=True)
class McpCallResult:
    """Transport-neutral result returned by a Plant MCP client."""

    payload: dict[str, object]
    is_error: bool


class TransientPlantToolError(RuntimeError):
    """A transient MCP failure eligible for bounded Agent-side retry."""


class PlantMcpClient(Protocol):
    """The narrow sync/async MCP surface the Adapter owns."""

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult: ...

    async def acall_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult: ...


@dataclass(frozen=True)
class StreamableHttpPlantMcpClient:
    """One bounded Streamable HTTP MCP session per call."""

    endpoint: str
    read_timeout_seconds: float = 30.0

    def call_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.acall_tool(name, arguments))
        raise RuntimeError("Use acall_tool() from an active event loop.")

    async def acall_tool(self, name: str, arguments: dict[str, object]) -> McpCallResult:
        async with Client(
            self.endpoint,
            read_timeout_seconds=self.read_timeout_seconds,
        ) as client:
            result = await client.call_tool(name, arguments)
        payload = result.structured_content
        if not isinstance(payload, dict):
            raise RuntimeError("Plant MCP result has no structured object payload.")
        return McpCallResult(payload=dict(payload), is_error=bool(result.is_error))


@dataclass(frozen=True)
class _ToolContract:
    name: str
    description: str
    model_input_schema: dict[str, Any]
    input_validator: Draft202012Validator
    output_validator: Draft202012Validator


class _ContractCatalog:
    def __init__(self, assets: Path) -> None:
        tool_document = _read_json(assets / _TOOL_SCHEMAS)
        canonical = _read_json(assets / _CANONICAL_SCHEMA)
        if tool_document.get("version") != "9.0.0":
            raise RuntimeError("Plant MCP Adapter requires Tool Contract 9.0.0.")
        definitions = tool_document.get("$defs")
        raw_tools = tool_document.get("tools")
        if not isinstance(definitions, dict) or not isinstance(raw_tools, list):
            raise RuntimeError("Invalid Plant Tool contract document.")
        registry = Registry().with_resource(
            _CANONICAL_SCHEMA,
            Resource.from_contents(canonical),
        )
        self.error_validator = _validator({"$ref": "#/$defs/toolError"}, definitions, registry)
        self.tools = tuple(_contract(raw, definitions, registry) for raw in raw_tools)


class PlantMcpAdapter:
    """Bind model-visible v7 Tools to the runtime context and MCP client.

    ``plant_id`` is read from ``runtime.context`` (supplied by the
    authenticated WATTWEAVE gateway) at tool-execution time and injected into
    every service request; the ``runtime`` parameter never appears in the
    model-visible Tool schema.
    """

    def __init__(
        self,
        client: PlantMcpClient,
        *,
        assets_directory: Path = _DEFAULT_ASSETS,
        presentation_enabled: bool = False,
    ) -> None:
        self._client = client
        self._presentation_enabled = presentation_enabled
        self._catalog = _ContractCatalog(assets_directory)

    def build_tools(self) -> list[BaseTool]:
        """Build seven Tools whose schemas omit identity and calls inject it."""
        return [self._build_tool(contract) for contract in self._catalog.tools]

    def _build_tool(self, contract: _ToolContract) -> BaseTool:
        def invoke(
            runtime: ToolRuntime[AgentRuntimeContext] | None = None, **arguments: object
        ) -> Any:
            request = self._request(contract, _context_plant_id(runtime), arguments)
            try:
                result = self._client.call_tool(contract.name, request)
            except (TimeoutError, httpx.TimeoutException, httpx.ConnectError) as exc:
                raise TransientPlantToolError("Plant service temporarily unavailable.") from exc
            data = self._result(contract, result)
            if (
                self._presentation_enabled
                and runtime is not None
                and runtime.store is not None
                and runtime.tool_call_id is not None
                and isinstance(runtime.context, AgentRuntimeContext)
            ):
                from wattweave_energy_agent.presentation.storage import wrap_result

                wrapped = wrap_result(
                    runtime.store, runtime.context, contract.name, data, runtime.tool_call_id
                )
                if "presentation" in wrapped:
                    return ToolMessage(
                        content=json.dumps(wrapped, ensure_ascii=False),
                        tool_call_id=runtime.tool_call_id,
                        name=contract.name,
                        additional_kwargs={"presentation": wrapped["presentation"]},
                    )
                return wrapped
            return data

        async def ainvoke(
            runtime: ToolRuntime[AgentRuntimeContext] | None = None, **arguments: object
        ) -> Any:
            request = self._request(contract, _context_plant_id(runtime), arguments)
            try:
                result = await self._client.acall_tool(contract.name, request)
            except (TimeoutError, httpx.TimeoutException, httpx.ConnectError) as exc:
                raise TransientPlantToolError("Plant service temporarily unavailable.") from exc
            data = self._result(contract, result)
            if (
                self._presentation_enabled
                and runtime is not None
                and runtime.store is not None
                and runtime.tool_call_id is not None
                and isinstance(runtime.context, AgentRuntimeContext)
            ):
                from wattweave_energy_agent.presentation.storage import awrap_result

                wrapped = await awrap_result(
                    runtime.store, runtime.context, contract.name, data, runtime.tool_call_id
                )
                if "presentation" in wrapped:
                    return ToolMessage(
                        content=json.dumps(wrapped, ensure_ascii=False),
                        tool_call_id=runtime.tool_call_id,
                        name=contract.name,
                        additional_kwargs={"presentation": wrapped["presentation"]},
                    )
                return wrapped
            return data

        return StructuredTool.from_function(
            func=invoke,
            coroutine=ainvoke,
            name=contract.name,
            description=contract.description,
            args_schema=contract.model_input_schema,
            infer_schema=False,
            handle_tool_error=True,
        )

    def _request(
        self,
        contract: _ToolContract,
        plant_id: str | None,
        model_arguments: Mapping[str, object],
    ) -> dict[str, object]:
        if "plantId" in model_arguments or "plant_id" in model_arguments:
            raise _tool_failure(
                "INVALID_ARGUMENT",
                "Plant identity must come from runtime context.",
            )
        if plant_id is None:
            raise _tool_failure(
                "NO_CURRENT_PLANT",
                "No Plant identity is attached to this run's runtime context.",
            )
        request = {"plantId": plant_id, **model_arguments}
        violation = _first_error(contract.input_validator, request)
        if violation is not None:
            raise _tool_failure("INVALID_ARGUMENT", violation.message)
        return request

    def _result(self, contract: _ToolContract, result: McpCallResult) -> dict[str, object]:
        validator = self._catalog.error_validator if result.is_error else contract.output_validator
        violation = _first_error(validator, result.payload)
        if violation is not None:
            raise _tool_failure(
                "CONTRACT_MISMATCH",
                "Plant MCP response failed Tool Contract validation.",
            )
        if result.is_error:
            visible_error = {
                key: value
                for key, value in result.payload.items()
                if key not in {"retryable", "retryAfterSeconds"}
            }
            if result.payload.get("code") == "TRANSIENT_FAILURE":
                raise TransientPlantToolError(
                    json.dumps(visible_error, ensure_ascii=False, sort_keys=True)
                )
            raise ToolException(json.dumps(visible_error, ensure_ascii=False, sort_keys=True))
        return result.payload


def _context_plant_id(runtime: ToolRuntime[AgentRuntimeContext] | None) -> str | None:
    """Read the gateway-supplied ``plant_id`` from the injected runtime."""
    context = getattr(runtime, "context", None)
    return getattr(context, "plant_id", None)


def _contract(
    raw: object,
    definitions: dict[str, Any],
    registry: Registry,
) -> _ToolContract:
    if not isinstance(raw, dict):
        raise RuntimeError("Plant Tool contract entry must be an object.")
    required = ("name", "description", "model_input_schema", "input_schema", "output_schema")
    if any(key not in raw for key in required):
        raise RuntimeError("Plant Tool contract entry is incomplete.")
    model_schema = _resolved_schema(raw["model_input_schema"], definitions)
    return _ToolContract(
        name=str(raw["name"]),
        description=str(raw["description"]),
        model_input_schema=model_schema,
        input_validator=_validator(raw["input_schema"], definitions, registry),
        output_validator=_validator(raw["output_schema"], definitions, registry),
    )


def _resolved_schema(schema: object, definitions: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise RuntimeError("Plant Tool schema must be an object.")
    if set(schema) == {"$ref"} and str(schema["$ref"]).startswith("#/$defs/"):
        root_name = str(schema["$ref"]).removeprefix("#/$defs/")
        root = definitions.get(root_name)
        if not isinstance(root, dict):
            raise RuntimeError(f"Unknown local contract definition: {root_name}")
        schema = root
    required: set[str] = set()
    pending = list(_local_references(schema))
    while pending:
        name = pending.pop()
        if name in required:
            continue
        definition = definitions.get(name)
        if not isinstance(definition, dict):
            raise RuntimeError(f"Unknown local contract definition: {name}")
        required.add(name)
        pending.extend(_local_references(definition))
    if not required:
        return dict(schema)
    return {
        "$defs": {name: definitions[name] for name in sorted(required)},
        **schema,
    }


def _local_references(value: object) -> set[str]:
    """Return the local `$defs` names reachable from one schema fragment."""
    if isinstance(value, dict):
        found = {
            ref.removeprefix("#/$defs/")
            for key, ref in value.items()
            if key == "$ref" and isinstance(ref, str) and ref.startswith("#/$defs/")
        }
        return found.union(*(_local_references(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_local_references(item) for item in value))
    return set()


def _validator(
    schema: object,
    definitions: dict[str, Any],
    registry: Registry,
) -> Draft202012Validator:
    resolved = _resolved_schema(schema, definitions)
    Draft202012Validator.check_schema(resolved)
    return Draft202012Validator(
        resolved,
        registry=registry,
        format_checker=FormatChecker(),
    )


def _first_error(validator: Draft202012Validator, payload: object) -> Any | None:
    errors = sorted(
        validator.iter_errors(payload),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )
    return errors[0] if errors else None


def _tool_failure(code: str, message: str) -> ToolException:
    return ToolException(
        json.dumps(
            {
                "code": code,
                "message": message,
                "retryable": False,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"Contract asset must be an object: {path}")
    return payload
