"""Immutable scoped snapshots and lightweight answer manifests in BaseStore."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from langgraph.store.base import BaseStore

from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.contracts import PresentationError, available

KINDS = ("presentation-results", "presentation-components", "presentation-answers")


def namespace(ctx: AgentRuntimeContext, kind: str) -> tuple[str, ...]:
    if not ctx.conversation_id or kind not in KINDS:
        raise ValueError("A trusted conversation and presentation namespace are required")
    return ("wattweave", kind, ctx.user_id, ctx.plant_id, ctx.conversation_id)


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def stable_id(prefix: str, value: str) -> str:
    return prefix + "_" + hashlib.sha256(value.encode()).hexdigest()[:32]


def result_record(name: str, data: dict[str, Any], call_id: str) -> dict[str, Any]:
    return {
        "version": 1,
        "contract_version": "9.0.0",
        "source_tool": name,
        "source_call_id": call_id,
        "content_hash": digest(data),
        "data": copy.deepcopy(data),
    }


def metadata(name: str, data: dict[str, Any], call_id: str) -> dict[str, Any]:
    result_ref = stable_id("result", call_id)
    return {
        "result_ref": result_ref,
        "available": available(name, data),
        "evidence_path": f"/artifacts/presentation_results/{result_ref}.json",
    }


def _check(old: Any, value: dict[str, Any]) -> None:
    if old is not None and old.value != value:
        raise PresentationError(
            "PRESENTATION_UNAVAILABLE", "Saved content conflicts with this execution."
        )


def put_immutable(store: BaseStore, ns: tuple[str, ...], key: str, value: dict[str, Any]) -> None:
    old = store.get(ns, key)
    _check(old, value)
    if old is None:
        store.put(ns, key, value)


async def aput_immutable(
    store: BaseStore, ns: tuple[str, ...], key: str, value: dict[str, Any]
) -> None:
    old = await store.aget(ns, key)
    _check(old, value)
    if old is None:
        await store.aput(ns, key, value)


def wrap_result(
    store: BaseStore, ctx: AgentRuntimeContext, name: str, data: dict[str, Any], call_id: str
) -> dict[str, Any]:
    if not available(name, data):
        return data
    try:
        meta = metadata(name, data, call_id)
        put_immutable(
            store, namespace(ctx, KINDS[0]), meta["result_ref"], result_record(name, data, call_id)
        )
        return {"data": data, "presentation": meta}
    except Exception:
        return {
            "data": data,
            "presentation": {
                "status": "UNAVAILABLE",
                "message": "Use this evidence in a text answer.",
            },
        }


async def awrap_result(
    store: BaseStore, ctx: AgentRuntimeContext, name: str, data: dict[str, Any], call_id: str
) -> dict[str, Any]:
    if not available(name, data):
        return data
    try:
        meta = metadata(name, data, call_id)
        await aput_immutable(
            store, namespace(ctx, KINDS[0]), meta["result_ref"], result_record(name, data, call_id)
        )
        return {"data": data, "presentation": meta}
    except Exception:
        return {
            "data": data,
            "presentation": {
                "status": "UNAVAILABLE",
                "message": "Use this evidence in a text answer.",
            },
        }


async def manifests(store: BaseStore | None, ctx: AgentRuntimeContext) -> list[dict[str, Any]]:
    if store is None:
        return []
    result: list[dict[str, Any]] = []
    offset = 0
    while True:
        items = await store.asearch(namespace(ctx, KINDS[2]), limit=100, offset=offset)
        result.extend(i.value for i in items)
        if len(items) < 100:
            return result
        offset += len(items)


async def events_for_answer(
    store: BaseStore, ctx: AgentRuntimeContext, answer_id: str
) -> list[dict[str, Any]]:
    manifest = await store.aget(namespace(ctx, KINDS[2]), answer_id)
    if manifest is None:
        return []
    events = []
    for b in manifest.value["blocks"]:
        if b["kind"] != "component":
            continue
        item = await store.aget(namespace(ctx, KINDS[1]), b["block_id"])
        if item is not None:
            events.append(item.value["event"])
    return events


def completed_event(manifest: dict[str, Any], block: dict[str, Any], status: str) -> dict[str, Any]:
    from wattweave_energy_agent.presentation.lifecycle import event_base

    return {**event_base(manifest, block), "status": status, "revision": 2}


def finish(
    store: BaseStore, ctx: AgentRuntimeContext, key: str, status: str
) -> list[dict[str, Any]]:
    old = store.get(namespace(ctx, KINDS[2]), key)
    if old is None:
        return []
    if old.value["status"] != "GENERATING":
        return []
    events = []
    for block in old.value["blocks"]:
        if block["kind"] != "component":
            continue
        existing = store.get(namespace(ctx, KINDS[1]), block["block_id"])
        if existing is None:
            event = completed_event(old.value, block, "CANCELED")
            put_immutable(
                store, namespace(ctx, KINDS[1]), block["block_id"], {"version": 1, "event": event}
            )
            events.append(event)
    manifest = {**old.value, "status": status, "revision": old.value["revision"] + 1}
    store.put(namespace(ctx, KINDS[2]), key, manifest)
    events.append({"type": "answer_manifest", "event_version": 1, "answer": manifest})
    return events


async def afinish(
    store: BaseStore, ctx: AgentRuntimeContext, key: str, status: str
) -> list[dict[str, Any]]:
    old = await store.aget(namespace(ctx, KINDS[2]), key)
    if old is None or old.value["status"] != "GENERATING":
        return []
    events = []
    for block in old.value["blocks"]:
        if block["kind"] != "component":
            continue
        existing = await store.aget(namespace(ctx, KINDS[1]), block["block_id"])
        if existing is None:
            event = completed_event(old.value, block, "CANCELED")
            await aput_immutable(
                store, namespace(ctx, KINDS[1]), block["block_id"], {"version": 1, "event": event}
            )
            events.append(event)
    manifest = {**old.value, "status": status, "revision": old.value["revision"] + 1}
    await store.aput(namespace(ctx, KINDS[2]), key, manifest)
    events.append({"type": "answer_manifest", "event_version": 1, "answer": manifest})
    return events
