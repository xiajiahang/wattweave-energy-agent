"""Two model tools; execution resolves saved facts, never calls Plant again."""

from __future__ import annotations

import logging
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.contracts import (
    CONTRACT,
    PresentationError,
    language,
    project,
    validate,
)
from wattweave_energy_agent.presentation.lifecycle import event_base, turn
from wattweave_energy_agent.presentation.storage import (
    KINDS,
    aput_immutable,
    digest,
    namespace,
    put_immutable,
    stable_id,
)


def prepare(
    runtime: ToolRuntime[AgentRuntimeContext],
    name: str,
    args: dict[str, Any],
    record: Any,
    manifest: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    schema = next(t["input_schema"] for t in CONTRACT["tools"] if t["name"] == name)
    validate(schema, args)
    if record is None or manifest is None:
        raise PresentationError(
            "RESULT_UNAVAILABLE", "Use an existing result_ref in this conversation."
        )
    block = next(
        (b for b in manifest.value["blocks"] if b.get("call_id") == runtime.tool_call_id), None
    )
    if block is None:
        raise PresentationError("PRESENTATION_UNAVAILABLE", "Use the evidence in a text answer.")
    event = {
        **event_base(manifest.value, block),
        "revision": 2,
        "status": "READY",
        "payload": project(name, record.value["data"], args, language(runtime.state["messages"])),
    }
    validate({"$ref": "#/$defs/event"}, event)
    snapshot = {
        "version": 1,
        "result_ref": args["result_ref"],
        "arguments": args,
        "content_hash": digest(event),
        "event": event,
    }
    return event, snapshot


def answer_key(runtime: ToolRuntime[AgentRuntimeContext]) -> str:
    messages = turn(runtime.state["messages"])
    if not messages or not messages[0].id:
        raise PresentationError("PRESENTATION_UNAVAILABLE", "Use the evidence in a text answer.")
    return stable_id("answer", messages[0].id)


def failure(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, PresentationError):
        return {"status": "FAILED", "code": exc.code, "message": str(exc)}
    return {
        "status": "FAILED",
        "code": "PRESENTATION_UNAVAILABLE",
        "message": "Use the available evidence in a text answer.",
    }


def build_tools() -> list[BaseTool]:
    def build(contract: dict[str, Any]) -> BaseTool:
        name = contract["name"]

        def invoke(runtime: ToolRuntime[AgentRuntimeContext], **args: Any) -> dict[str, Any]:
            try:
                validate(contract["input_schema"], args)
                store, ctx = runtime.store, runtime.context
                if store is None or ctx is None:
                    raise PresentationError("PRESENTATION_UNAVAILABLE", "Use a text answer.")
                record = store.get(namespace(ctx, KINDS[0]), args.get("result_ref", ""))
                manifest = store.get(namespace(ctx, KINDS[2]), answer_key(runtime))
                event, snapshot = prepare(runtime, name, args, record, manifest)
                put_immutable(store, namespace(ctx, KINDS[1]), event["block_id"], snapshot)
                runtime.stream_writer(event)
                return {"status": "READY", "component_id": event["block_id"]}
            except Exception as exc:
                outcome = failure(exc)
                try:
                    _save_failure(runtime, outcome)
                except Exception:
                    logging.getLogger(__name__).warning("Presentation failure could not be saved")
                return outcome

        async def ainvoke(runtime: ToolRuntime[AgentRuntimeContext], **args: Any) -> dict[str, Any]:
            try:
                validate(contract["input_schema"], args)
                store, ctx = runtime.store, runtime.context
                if store is None or ctx is None:
                    raise PresentationError("PRESENTATION_UNAVAILABLE", "Use a text answer.")
                record = await store.aget(namespace(ctx, KINDS[0]), args.get("result_ref", ""))
                manifest = await store.aget(namespace(ctx, KINDS[2]), answer_key(runtime))
                event, snapshot = prepare(runtime, name, args, record, manifest)
                await aput_immutable(store, namespace(ctx, KINDS[1]), event["block_id"], snapshot)
                runtime.stream_writer(event)
                return {"status": "READY", "component_id": event["block_id"]}
            except Exception as exc:
                outcome = failure(exc)
                try:
                    await _asave_failure(runtime, outcome)
                except Exception:
                    logging.getLogger(__name__).warning("Presentation failure could not be saved")
                return outcome

        return StructuredTool.from_function(
            func=invoke,
            coroutine=ainvoke,
            name=name,
            description=contract["description"],
            args_schema={**contract["input_schema"], "$defs": CONTRACT["$defs"]},
            infer_schema=False,
        )

    return [build(c) for c in CONTRACT["tools"]]


def _failure_event(runtime: Any, manifest: Any) -> dict[str, Any] | None:
    if manifest is None:
        return None
    block = next(
        (b for b in manifest.value["blocks"] if b.get("call_id") == runtime.tool_call_id), None
    )
    if block is None:
        return None
    return {
        **event_base(manifest.value, block),
        "status": "FAILED",
        "revision": 2,
        "message": "此内容暂时无法展示"
        if language(runtime.state["messages"]) == "zh"
        else "This content could not be displayed.",
    }


def _save_failure(runtime: Any, outcome: Any) -> None:
    manifest = runtime.store.get(namespace(runtime.context, KINDS[2]), answer_key(runtime))
    event = _failure_event(runtime, manifest)
    if event is not None:
        put_immutable(
            runtime.store,
            namespace(runtime.context, KINDS[1]),
            event["block_id"],
            {"version": 1, "event": event},
        )
        runtime.stream_writer(event)


async def _asave_failure(runtime: Any, outcome: Any) -> None:
    manifest = await runtime.store.aget(namespace(runtime.context, KINDS[2]), answer_key(runtime))
    event = _failure_event(runtime, manifest)
    if event is not None:
        await aput_immutable(
            runtime.store,
            namespace(runtime.context, KINDS[1]),
            event["block_id"],
            {"version": 1, "event": event},
        )
        runtime.stream_writer(event)
