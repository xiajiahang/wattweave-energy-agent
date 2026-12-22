"""Server-owned cleanup of one exact conversation namespace."""

from langgraph.store.base import BaseStore

from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace


async def delete_conversation_artifacts(store: BaseStore, ctx: AgentRuntimeContext) -> None:
    from wattweave_energy_agent.presentation.storage import KINDS
    from wattweave_energy_agent.presentation.storage import namespace as presentation_namespace

    for ns in [artifact_namespace(ctx), *(presentation_namespace(ctx, kind) for kind in KINDS)]:
        await _delete_namespace(store, ns)


async def _delete_namespace(store: BaseStore, namespace: tuple[str, ...]) -> None:
    while True:
        items = await store.asearch(namespace, limit=100)
        if not items:
            return
        for item in items:
            if item.namespace != namespace:
                raise ValueError("Unexpected descendant artifact namespace")
            await store.adelete(namespace, item.key)
