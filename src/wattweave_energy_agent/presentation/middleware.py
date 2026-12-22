"""Allocate all answer positions before tools run; preserve offloaded references."""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import AgentMiddleware

from wattweave_energy_agent.presentation.lifecycle import build_manifest, event_base, turn
from wattweave_energy_agent.presentation.storage import KINDS, afinish, finish, namespace, stable_id


class PresentationMiddleware(AgentMiddleware):
    def _key(self, state: Any) -> str | None:
        messages = turn(state["messages"])
        return stable_id("answer", messages[0].id) if messages and messages[0].id else None

    def after_model(self, state: Any, runtime: Any) -> None:
        key = self._key(state)
        if key is None:
            return
        ns = namespace(runtime.context, KINDS[2])
        old = runtime.store.get(ns, key)
        manifest = build_manifest(state["messages"], old.value if old else None)
        if manifest is not None:
            runtime.store.put(ns, key, manifest)
            self._emit(runtime, manifest, old.value if old else None)

    async def aafter_model(self, state: Any, runtime: Any) -> None:
        key = self._key(state)
        if key is None:
            return
        ns = namespace(runtime.context, KINDS[2])
        old = await runtime.store.aget(ns, key)
        manifest = build_manifest(state["messages"], old.value if old else None)
        if manifest is not None:
            await runtime.store.aput(ns, key, manifest)
            self._emit(runtime, manifest, old.value if old else None)

    def _emit(self, runtime: Any, manifest: Any, old: Any) -> None:
        runtime.stream_writer({"type": "answer_manifest", "event_version": 1, "answer": manifest})
        seen = {b["block_id"] for b in old["blocks"]} if old else set()
        for b in manifest["blocks"]:
            if b["kind"] == "component" and b["block_id"] not in seen:
                runtime.stream_writer({**event_base(manifest, b), "status": "PENDING"})

    def after_agent(self, state: Any, runtime: Any) -> None:
        key = self._key(state)
        if key is None:
            return
        for event in finish(runtime.store, runtime.context, key, "COMPLETE"):
            runtime.stream_writer(event)

    async def aafter_agent(self, state: Any, runtime: Any) -> None:
        key = self._key(state)
        if key is None:
            return
        for event in await afinish(runtime.store, runtime.context, key, "COMPLETE"):
            runtime.stream_writer(event)
