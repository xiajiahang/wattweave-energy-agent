"""Portable terminal checkpoints via public saver APIs, plus external trial resources."""

from __future__ import annotations

import base64
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.store.base import BaseStore

from wattweave_energy_agent.evaluation.suite.assets import (
    digest,
    read_json,
    tree_hashes,
    verify_files,
    write_json,
)


def validate_messages(messages: list[Any]) -> None:
    pending: set[str] = set()
    seen: set[str] = set()
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                call_id = call.get("id")
                if not call_id:
                    raise ValueError("Tool call ID is required")
                if call_id in seen:
                    raise ValueError("Duplicate historical tool call ID")
                seen.add(call_id)
                pending.add(call_id)
        elif isinstance(message, ToolMessage):
            if message.tool_call_id not in pending:
                raise ValueError("Unpaired ToolMessage in snapshot")
            pending.remove(message.tool_call_id)
    if pending:
        raise ValueError("Unfinished tool calls in snapshot")


def validate_snapshot(directory: Path) -> dict[str, Any]:
    metadata = read_json(directory / "snapshot.json")
    if metadata.get("schemaVersion") != "1.0.0" or metadata.get("terminal") is not True:
        raise ValueError("Snapshot must be a terminal Suite snapshot")
    receipt = read_json(directory / "snapshot.receipt.json")
    if receipt["hash"] != digest(directory / "snapshot.json"):
        raise ValueError("Snapshot manifest hash mismatch")
    verify_files(directory, metadata["files"])
    if metadata.get("store") not in {"NOT_USED", "CONVERSATION_FILES_V1"}:
        raise ValueError("Unsupported snapshot Store format")
    if metadata.get("store") == "CONVERSATION_FILES_V1":
        read_store_files(directory)
    decode_checkpoint(directory)
    return dict(metadata)


def decode_checkpoint(directory: Path) -> Any:
    value = read_json(directory / "checkpoint.json")
    # No pickle fallback; accept the framework's msgpack codec only.
    if value["type"] != "msgpack":
        raise ValueError("Unsupported checkpoint serialization")
    decoded = JsonPlusSerializer(allowed_msgpack_modules=None).loads_typed(
        (value["type"], base64.b64decode(value["data"]))
    )
    channels = decoded["channel_values"]
    if any(
        value
        for key, value in channels.items()
        if key.startswith("branch:to:") or key == "__pregel_tasks"
    ):
        raise ValueError("Snapshot contains scheduled work")
    validate_messages(channels.get("messages", []))
    return decoded


def export_snapshot(
    *,
    directory: Path,
    graph: Any,
    saver: Any,
    config: dict[str, Any],
    binding: dict[str, Any],
    clock: datetime,
    turn_ids: list[str],
    compatibility: str,
    skills: Path,
    shared: Path,
    database: Path | None,
    history: dict[str, Any],
    active_fixture_ref: str | None = None,
    store: BaseStore | None = None,
    namespace: tuple[str, ...] | None = None,
) -> None:
    state = graph.get_state(config)
    if state.next or state.tasks:
        raise ValueError("Only completed turn states can be exported")
    validate_messages(state.values.get("messages", []))
    checkpoint = saver.get_tuple(config)
    if checkpoint is None or checkpoint.pending_writes:
        raise ValueError("Snapshot has no complete checkpoint")
    directory.mkdir(parents=True, exist_ok=False)
    # Delta channels may omit values from get_tuple and reconstruct from saver history.
    # Materialize terminal graph values as native channel seeds for portable restoration.
    portable = {
        **checkpoint.checkpoint,
        "channel_values": {**checkpoint.checkpoint["channel_values"], **state.values},
    }
    kind, data = JsonPlusSerializer(allowed_msgpack_modules=None).dumps_typed(portable)
    write_json(
        directory / "checkpoint.json", {"type": kind, "data": base64.b64encode(data).decode()}
    )
    # Audit values are serialized with the same native codec to compare reducers exactly.
    kind, data = JsonPlusSerializer(allowed_msgpack_modules=None).dumps_typed(state.values)
    write_json(directory / "state.json", {"type": kind, "data": base64.b64encode(data).decode()})
    write_json(directory / "history.json", history)
    shutil.copytree(skills, directory / "skills")
    shutil.copytree(shared, directory / "shared")
    if database:
        shutil.copy2(database, directory / "plant.db")
    if store is not None:
        if namespace is None:
            raise ValueError("Snapshot Store requires a conversation namespace")
        entries = []
        offset = 0
        while True:
            items = store.search(namespace, limit=100, offset=offset)
            if not items:
                break
            for item in items:
                if item.namespace != namespace:
                    raise ValueError("Unexpected descendant namespace")
                entries.append({"key": item.key, "value": item.value})
            offset += len(items)
        write_json(directory / "store.json", entries)
    files = tree_hashes(directory)
    write_json(
        directory / "snapshot.json",
        {
            "schemaVersion": "1.0.0",
            "terminal": True,
            "binding": binding,
            "threadId": config["configurable"]["thread_id"],
            "clock": clock.isoformat(),
            "turnIds": turn_ids,
            "compatibility": compatibility,
            "checkpointMetadata": checkpoint.metadata,
            "files": files,
            "store": "CONVERSATION_FILES_V1" if store is not None else "NOT_USED",
            "hasDatabase": database is not None,
            "activeFixtureRef": active_fixture_ref,
        },
    )
    write_json(directory / "snapshot.receipt.json", {"hash": digest(directory / "snapshot.json")})


def restore_checkpoint(directory: Path, *, graph: Any, saver: Any, config: dict[str, Any]) -> None:
    metadata = validate_snapshot(directory)
    checkpoint = decode_checkpoint(directory)
    if saver.get_tuple(config) is not None:
        raise ValueError("Restore needs a fresh checkpointer")
    # Public saver API preserves channel versions and terminal scheduling. No reducer replay.
    saver.put(
        {"configurable": {**config["configurable"], "checkpoint_ns": ""}},
        checkpoint,
        metadata["checkpointMetadata"],
        checkpoint["channel_versions"],
    )
    state = graph.get_state(config)
    if state.next or state.tasks:
        raise ValueError("Restored checkpoint schedules pending work")
    audit = read_json(directory / "state.json")
    expected = JsonPlusSerializer(allowed_msgpack_modules=None).loads_typed(
        (audit["type"], base64.b64decode(audit["data"]))
    )
    if state.values != expected:
        raise ValueError("Restored state differs from exported values")
    validate_messages(state.values.get("messages", []))


def read_store_files(directory: Path) -> dict[str, dict[str, Any]]:
    from deepagents.backends.utils import validate_path

    entries = read_json(directory / "store.json")
    files = {}
    for entry in entries:
        key = entry["key"]
        if not isinstance(key, str) or validate_path(key) != key or key in files:
            raise ValueError("Invalid or duplicate Store file key")
        value = entry["value"]
        if not isinstance(value, dict) or not isinstance(value.get("content"), str):
            raise ValueError("Invalid Store file content")
        files[key] = value
    return files


def restore_store(directory: Path, store: BaseStore, namespace: tuple[str, ...]) -> None:
    metadata = validate_snapshot(directory)
    if store.search(namespace, limit=1):
        raise ValueError("Restore requires a fresh conversation namespace")
    if metadata["store"] == "CONVERSATION_FILES_V1":
        files = read_store_files(directory)
        for key, value in files.items():
            store.put(namespace, key, value)
        actual = {}
        offset = 0
        while items := store.search(namespace, limit=100, offset=offset):
            actual.update({item.key: item.value for item in items})
            offset += len(items)
        if actual != files:
            raise ValueError("Restored Store differs from exported files")
