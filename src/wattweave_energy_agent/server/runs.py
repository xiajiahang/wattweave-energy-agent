"""Run streaming: adapt the DeepAgent graph to LangGraph protocol events.

``AgentRunner`` is the narrow seam the server needs. The real runner wraps
``AgentHandle.agent``; ``fake_runner.FakeAgentRunner`` is the scripted
implementation used by hermetic tests and the Playwright e2e (spec §7).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage, message_to_dict
from langgraph.store.base import BaseStore

from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.contracts import PresentationError, validate
from wattweave_energy_agent.presentation.storage import afinish, manifests
from wattweave_energy_agent.usage_guard import is_model_refusal


class AgentRunner(Protocol):
    """What the server needs from an agent: stream runs, read state."""

    def astream(
        self,
        payload: dict[str, Any],
        *,
        context: Any,
        config: dict[str, Any],
        stream_mode: list[str],
    ) -> AsyncIterator[tuple[str, Any]]: ...

    async def aget_state(self, config: dict[str, Any]) -> Any: ...


def flatten_message(message: BaseMessage) -> dict[str, Any]:
    """Serialize a message as a flat dict ``{type, content, id, ...}``.

    The SDK's live-tuple path feeds dicts through ``coerceMessageLikeToMessage``,
    which does not unwrap a nested ``{type, data}`` envelope — the id would be
    lost and the chunk dropped ("No message ID found"). The flat shape is what
    the official LangGraph Server puts on the wire and what the SDK itself
    produces client-side (``toMessageDict``).
    """
    envelope = message_to_dict(message)
    data = envelope["data"]
    if isinstance(data.get("content"), list):
        data["content"] = [
            block
            for block in data["content"]
            if not isinstance(block, dict) or block.get("type") != "reasoning"
        ]
    # Preserve internal reasoning replay items only in graph state.
    data["additional_kwargs"] = {
        key: value
        for key, value in data.get("additional_kwargs", {}).items()
        if key not in {"reasoning", "reasoning_content", "observation_source"}
    }
    return {**data, "type": envelope["type"]}


def serialize_values(values: dict[str, Any]) -> dict[str, Any]:
    """Serialize a state dict; LangChain messages go through flatten_message."""
    return {
        key: [
            flatten_message(m)
            for m in value
            if m.additional_kwargs.get("lc_source") != "summarization"
            and not (isinstance(m, ToolMessage) and m.name == "task")
        ]
        if key == "messages"
        else value
        for key, value in values.items()
        if not key.startswith("_summarization_")
    }


async def run_events(
    runner: AgentRunner,
    payload: dict[str, Any],
    *,
    context: Any,
    run_config: dict[str, Any],
    presentation_store: BaseStore | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """Yield ``(event, data)`` protocol events for one run.

    Ordering: ``metadata`` first, then ``messages`` per token chunk and
    ``values`` per state emission, then ``end`` (or ``error`` + ``end``).

    Token chunks use the legacy ``messages`` event name with a
    ``[message_dict, metadata_dict]`` tuple — that is the shape
    ``@langchain/langgraph-sdk``'s ``matchEventType`` consumes
    (``messages/partial`` is type-only and silently ignored by the hook).
    """
    root_id = uuid.uuid4()
    run_id = root_id.hex
    run_config = {**run_config, "run_id": root_id}
    yield "metadata", {"run_id": run_id}
    termination = "STOPPED"
    has_answer = False

    async def finalize(status: str) -> list[dict[str, Any]]:
        if presentation_store is None or not isinstance(context, AgentRuntimeContext):
            return []
        events = []
        for answer in await manifests(presentation_store, context):
            if answer["status"] == "GENERATING":
                events.extend(
                    await afinish(presentation_store, context, answer["answer_id"], status)
                )
        return events

    async def safely_finalize(status: str) -> list[dict[str, Any]]:
        try:
            return await asyncio.wait_for(asyncio.shield(finalize(status)), timeout=5)
        except Exception:
            logging.getLogger(__name__).warning("Presentation finalization incomplete")
            return []

    try:
        async for mode, chunk in runner.astream(
            payload,
            context=context,
            config=run_config,
            stream_mode=["messages", "values", "custom", "tasks"],
        ):
            if mode == "messages":
                message_chunk, metadata = chunk
                # Keep compaction, analysis drafts and task reports out of the public stream.
                if (
                    metadata.get("lc_source") == "summarization"
                    or metadata.get("lc_agent_name") == "home-energy-analysis"
                    or (isinstance(message_chunk, ToolMessage) and message_chunk.name == "task")
                ):
                    continue
                visible = flatten_message(message_chunk)
                if visible["type"] in {"ai", "AIMessageChunk"}:
                    has_answer = has_answer or has_visible_text(visible.get("content"))
                yield "messages", [visible, metadata]
            elif mode == "values":
                values = serialize_values(chunk)
                for message in reversed(values.get("messages", [])):
                    if message["type"] == "human":
                        break
                    if message["type"] in {"ai", "AIMessageChunk"}:
                        has_answer = has_answer or has_visible_text(message.get("content"))
                if presentation_store is not None:
                    values["answer_manifest"] = await manifests(presentation_store, context)
                yield "values", values
            elif mode == "tasks" and chunk.get("name") == "tools":
                # Native execution lifecycle only; never forward task state or results.
                task_event = {"id": chunk["id"], "name": "tools"}
                if "input" in chunk:
                    calls = chunk["input"]
                    if not isinstance(calls, list):
                        continue
                    task_event["input"] = [
                        {"name": call["name"]}
                        for call in calls
                        if isinstance(call, dict) and isinstance(call.get("name"), str)
                    ]
                else:
                    task_event["result"] = []
                yield "tasks", task_event
            elif mode == "custom":
                try:
                    validate({"$ref": "#/$defs/customEvent"}, chunk)
                except PresentationError:
                    logging.getLogger(__name__).warning("Invalid presentation event dropped")
                    continue
                if chunk.get("type") == "presentation" and chunk.get("status") == "READY":
                    has_answer = True
                yield "custom", chunk
        termination = "COMPLETE"
        for event in await safely_finalize(termination):
            yield "custom", event
        yield "end", {"run_id": run_id}
    except asyncio.CancelledError:
        termination = "STOPPED"
        raise
    except Exception as exc:  # noqa: BLE001 — one terminal event for execution failures
        termination = "FAILED"
        logging.getLogger(__name__).exception("Agent run failed run_id=%s", run_id)
        try:
            await asyncio.wait_for(repair_interrupted_tools(runner, run_config), timeout=5)
        except TimeoutError:
            logging.getLogger(__name__).warning("Interrupted tool state repair timed out")
        for event in await safely_finalize(termination):
            yield "custom", event
        error = {"message": failure_message(has_answer)}
        if is_model_refusal(exc):
            error["code"] = "MODEL_UNAVAILABLE"
        yield "error", error
        yield "end", {"run_id": run_id}

    finally:
        # Generator close, transport disconnect and explicit cancellation all
        # persist the terminal state; do not infer success from disconnect.
        await safely_finalize(termination)


def has_visible_text(content: Any) -> bool:
    """Match answer visibility, excluding reasoning blocks and inline think text."""
    if isinstance(content, str):
        if "</think>" in content:
            content = content.rsplit("</think>", 1)[-1]
        elif "<think>" in content:
            return False
        return bool(content.strip())
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "text"
        and has_visible_text(block.get("text")) for block in content
    )


def failure_message(has_answer: bool) -> str:
    """Application text, never added to model messages."""
    if has_answer:
        return "本次处理遇到问题，回答尚未完成，请稍后重试。"
    return "本次处理遇到问题，暂时无法完成，请稍后重试。"


async def repair_interrupted_tools(runner: AgentRunner, config: dict[str, Any]) -> None:
    """Pair persisted calls with interruption results; keep completed results intact."""
    update = getattr(runner, "aupdate_state", None)
    if update is None:
        return
    try:
        snapshot = await runner.aget_state(config)
        messages = snapshot.values.get("messages", [])
        # Only the current turn can need repair. Historical calls are untouched.
        current: list[BaseMessage] = []
        for message in reversed(messages):
            if message.type == "human":
                break
            current.append(message)
        completed = {m.tool_call_id for m in current if isinstance(m, ToolMessage)}
        missing = [
            ToolMessage(
                content="This tool call was interrupted before its result was available.",
                tool_call_id=call["id"], name=call["name"], status="error",
            )
            for message in reversed(current) if isinstance(message, AIMessage)
            for call in message.tool_calls if call["id"] not in completed
        ]
        if missing:
            await update(config, {"messages": missing}, as_node="tools")
    except Exception:  # noqa: BLE001 — repair cannot hide the original failure
        logging.getLogger(__name__).exception("Interrupted tool state repair failed")
