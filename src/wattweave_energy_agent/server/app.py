"""FastAPI assembly: the LangGraph protocol subset (spec §4.2).

Trust boundary: the browser sends only a bearer token and a plant_id
*reference*; user_id, timezone, and ``AgentRuntimeContext`` are assembled
here, server-side (Decision D4). Thread ownership is checked on every
thread-scoped route (spec §4.3).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from wattweave_energy_agent.config import Settings, get_settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.observability.model_calls import ModelObservationCollector
from wattweave_energy_agent.presentation.storage import events_for_answer, manifests
from wattweave_energy_agent.server.auth import Principal, principal_from_token
from wattweave_energy_agent.server.feedback_sync import (
    Deliver,
    FeedbackSync,
    LangSmithFeedbackDelivery,
)
from wattweave_energy_agent.server.observations import ObservationStore
from wattweave_energy_agent.server.plants import plants_router, resolve_plant
from wattweave_energy_agent.server.runs import AgentRunner, run_events, serialize_values
from wattweave_energy_agent.server.sse import encode_event
from wattweave_energy_agent.server.threads import ThreadRegistry, derive_thread_id
from wattweave_energy_agent.usage_guard import ModelUsage, UsageGuard, UsageLimits

_LOG = logging.getLogger(__name__)


class CreateThreadBody(BaseModel):
    """POST /threads — plantId is a *reference*; resolved server-side (D4)."""

    metadata: dict[str, Any] = {}


class RunStreamBody(BaseModel):
    """POST /threads/{id}/runs/stream — LangGraph protocol subset shape."""

    input: dict[str, Any]
    assistant_id: str | None = None
    config: dict[str, Any] | None = None
    stream_mode: list[str] | None = None


class HistoryBody(BaseModel):
    """POST /threads/{id}/history — the SDK's hydration call (R1).

    V1 returns an empty page: refresh-restore reads /state, and subagent
    namespaces come from live stream metadata (spec §4.2). An unimplemented
    history makes the SDK retry forever, so the endpoint must answer 200.
    """

    limit: int | None = None
    before: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    checkpoint: dict[str, Any] | None = None


class FeedbackBody(BaseModel):
    rating: str
    comment: str | None = None


def _public_values(serialized: dict[str, Any]) -> dict[str, Any]:
    """Current version publishes protocol values without PII transformation."""
    return serialized


class ActiveRunRegistry:
    """One active run per thread (V1); keyed by thread_id for cancel."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def start(self, thread_id: str, task: asyncio.Task[Any]) -> None:
        self._tasks[thread_id] = task

    def pop(self, thread_id: str) -> None:
        self._tasks.pop(thread_id, None)

    def cancel(self, thread_id: str) -> bool:
        task = self._tasks.get(thread_id)
        if task is None:
            return False
        task.cancel()
        return True

    def active_thread_ids(self) -> list[str]:
        return list(self._tasks)


def build_real_runner(
    settings: Settings,
    checkpointer: Any,
    artifact_store: Any,
    *,
    clock: Callable[[], datetime] | None = None,
) -> AgentRunner:
    """Build the real DeepAgent runner (harness mode from Settings)."""
    from wattweave_energy_agent.agent import create_home_energy_agent

    handle = create_home_energy_agent(
        settings=settings, checkpointer=checkpointer, store=artifact_store, clock=clock
    )
    return cast(AgentRunner, handle.agent)


def create_app(
    *,
    runner: AgentRunner | None = None,
    settings: Settings | None = None,
    usage_guard: UsageGuard | None = None,
    feedback_delivery: Deliver | None = None,
    clock: Callable[[], datetime] | None = None,
    trace_metadata: Mapping[str, str] | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    # Trusted process assembly only; HTTP input cannot set clock or provenance.
    trusted_trace_metadata = dict(trace_metadata or {})
    reserved_scope = {"wattweave_traffic_source", "wattweave_entrypoint", "wattweave_trace_role"}
    if reserved_scope & trusted_trace_metadata.keys():
        raise ValueError("trace_metadata cannot replace deployment scope")
    if runner is None and usage_guard is None:
        if not settings.usage_redis_url:
            raise RuntimeError(
                "WATTWEAVE_AGENT_USAGE_REDIS_URL is required for the real chat server"
            )
        from redis import Redis

        usage_guard = UsageGuard(
            Redis.from_url(settings.usage_redis_url),
            UsageLimits.for_model(
                settings.model,
                monthly_requests=settings.usage_monthly_requests,
                requests_per_minute=settings.usage_requests_per_minute,
                monthly_usd=settings.usage_monthly_usd,
            ),
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if usage_guard is not None:
            await asyncio.to_thread(usage_guard.recover_interrupted)
        if runner is not None:
            # Injected runners are hermetic unless a feedback transport is explicitly provided.
            if feedback_delivery is not None:
                app.state.feedback_sync = FeedbackSync(app.state.thread_registry, feedback_delivery)
                app.state.feedback_sync.start()
            try:
                yield
            finally:
                if app.state.feedback_sync is not None:
                    await app.state.feedback_sync.close()
                await app.state.title_tasks.close()
            return
        if not settings.database_url:
            raise RuntimeError("WATTWEAVE_AGENT_DATABASE_URL is required for the real chat server")
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from langgraph.store.postgres.aio import AsyncPostgresStore
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool, ConnectionPool

        from wattweave_energy_agent.server.storage import PostgresThreadStore

        sync_pool = ConnectionPool(settings.database_url, open=False, min_size=1)
        async_pool = AsyncConnectionPool(
            settings.database_url,
            open=False,
            min_size=1,
            kwargs={"autocommit": True, "row_factory": dict_row},
        )
        try:
            sync_pool.open()
            await async_pool.open()
            sync_pool.wait()
            await async_pool.wait()
            store = PostgresThreadStore(sync_pool)
            store.setup()
            saver = AsyncPostgresSaver(cast(Any, async_pool))
            await saver.setup()
            app.state.thread_registry = store
            app.state.observation_store = ObservationStore(sync_pool)
            app.state.observation_store.setup()
            app.state.title_tasks = TitleTasks(
                settings, store, usage_guard, app.state.observation_store
            )
            artifact_store = AsyncPostgresStore(cast(Any, async_pool))
            await artifact_store.setup()
            app.state.artifact_store = artifact_store
            app.state.checkpointer = saver
            app.state.runner = build_real_runner(settings, saver, artifact_store, clock=clock)
            if (
                settings.enable_tracing
                and settings.tracing_provider == "langsmith"
                and settings.langsmith_tracing
                and settings.langsmith_api_key
            ):
                try:
                    delivery = feedback_delivery or LangSmithFeedbackDelivery(settings)
                    app.state.feedback_sync = FeedbackSync(store, delivery)
                    app.state.feedback_sync.start()
                except Exception:
                    _LOG.warning("Feedback sync initialization unavailable")
            yield
        finally:
            if app.state.feedback_sync is not None:
                await app.state.feedback_sync.close()
            await app.state.title_tasks.close()
            app.state.runner = None
            from wattweave_energy_agent.observability.tracing import shutdown_tracing

            try:
                await asyncio.wait_for(asyncio.to_thread(shutdown_tracing), timeout=10)
            except TimeoutError:
                _LOG.warning("Tracing shutdown exceeded deadline")
            await async_pool.close()
            sync_pool.close()

    from wattweave_energy_agent.server.titles import TitleTasks

    app = FastAPI(title="WattWeave Energy Agent — Chat Server", lifespan=lifespan)
    app.state.settings = settings
    app.state.runner = runner
    app.state.thread_registry = ThreadRegistry() if runner is not None else None
    app.state.feedback_sync = None
    app.state.active_runs = ActiveRunRegistry()
    app.state.usage_guard = usage_guard
    app.state.artifact_store = None
    app.state.checkpointer = None
    app.state.observation_store = ObservationStore()
    app.state.title_tasks = TitleTasks(
        settings, app.state.thread_registry, usage_guard, app.state.observation_store
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def limit_request_body(request: Request, call_next: Any) -> Any:
        if request.method in {"POST", "PUT", "PATCH"}:
            chunks: list[bytes] = []
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > 16 * 1024:
                    from fastapi.responses import JSONResponse

                    return JSONResponse(
                        status_code=413, content={"detail": "request body too large"}
                    )
                chunks.append(chunk)
            request._body = b"".join(chunks)
        return await call_next(request)

    def get_principal(request: Request) -> Principal:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip() if scheme.lower() == "bearer" else ""
        return principal_from_token(token, settings)

    principal_dependency: Any = Depends(get_principal)

    app.include_router(plants_router(settings), dependencies=[Depends(get_principal)])

    def get_runner() -> AgentRunner:
        if app.state.runner is None:
            raise RuntimeError("Agent server has not completed PostgreSQL startup")
        return cast(AgentRunner, app.state.runner)

    @app.get("/info")
    def info() -> dict[str, str]:
        return {"version": "0.1.0"}

    @app.post("/threads")
    def create_thread(
        body: CreateThreadBody, principal: Principal = principal_dependency
    ) -> dict[str, Any]:
        plant_id = body.metadata.get("plantId")
        if not plant_id:
            raise HTTPException(status_code=422, detail="metadata.plantId is required")
        resolve_plant(settings, plant_id)  # 404 on unknown plant
        thread_id = derive_thread_id(principal.user_id, plant_id)
        record = app.state.thread_registry.register(principal.user_id, plant_id, thread_id)
        return {
            "thread_id": thread_id,
            "metadata": {"plantId": record.plant_id},
            "created_at": record.created_at,
            "updated_at": record.created_at,
            "status": "idle",
            "config": {"configurable": {"thread_id": thread_id}},
        }

    @app.get("/threads")
    def list_threads(
        principal: Principal = principal_dependency,
    ) -> list[dict[str, Any]]:
        return [
            {
                "threadId": r.thread_id,
                "plantId": r.plant_id,
                "createdAt": r.created_at,
                "updatedAt": r.updated_at,
                "title": r.title,
                "titleSource": r.title_source,
                "titleStatus": r.title_status,
            }
            for r in app.state.thread_registry.list_for(principal.user_id)
            if not r.deleting
        ]

    def _owned_thread(thread_id: str, principal: Principal) -> dict[str, str]:
        record = app.state.thread_registry.get(principal.user_id, thread_id)
        if record is None:
            raise HTTPException(status_code=404, detail="thread not found")
        if record.deleting:
            raise HTTPException(status_code=410, detail="thread deletion pending")
        resolve_plant(settings, record.plant_id)
        return {"plant_id": record.plant_id, "user_id": record.user_id}

    @app.delete("/threads/{thread_id}")
    async def delete_thread(
        thread_id: str,
        principal: Principal = principal_dependency,
    ) -> dict[str, bool]:
        from wattweave_energy_agent.artifacts import delete_conversation_artifacts

        record = app.state.thread_registry.get(principal.user_id, thread_id)
        if record is None:
            raise HTTPException(status_code=404, detail="thread not found")
        plant = resolve_plant(settings, record.plant_id)
        if thread_id in app.state.active_runs.active_thread_ids():
            raise HTTPException(status_code=409, detail="run already active")
        if not app.state.thread_registry.begin_delete(principal.user_id, thread_id):
            raise HTTPException(status_code=409, detail="run already active")
        try:
            checkpoint = app.state.checkpointer
            if checkpoint is not None:
                await checkpoint.adelete_thread(thread_id)
            else:
                await cast(Any, get_runner()).adelete_thread(thread_id)
            if app.state.artifact_store is not None:
                await delete_conversation_artifacts(
                    app.state.artifact_store,
                    AgentRuntimeContext(
                        user_id=principal.user_id,
                        plant_id=record.plant_id,
                        timezone=plant.timezone,
                        conversation_id=thread_id,
                    ),
                )
            app.state.thread_registry.finish_delete(principal.user_id, thread_id)
            app.state.observation_store.delete_ephemeral(thread_id)
        except Exception as exc:
            raise HTTPException(
                status_code=503, detail="thread cleanup incomplete; retry deletion"
            ) from exc
        return {"deleted": True}

    @app.get("/threads/{thread_id}/state")
    async def thread_state(
        thread_id: str, principal: Principal = principal_dependency
    ) -> dict[str, Any]:
        parsed = _owned_thread(thread_id, principal)
        snapshot = await get_runner().aget_state({"configurable": {"thread_id": thread_id}})
        values = getattr(snapshot, "values", {}) or {}
        public = _public_values(serialize_values(values))
        plant = resolve_plant(settings, parsed["plant_id"])
        ctx = AgentRuntimeContext(
            principal.user_id, plant.plant_id, plant.timezone, conversation_id=thread_id
        )
        public["answer_manifest"] = await manifests(app.state.artifact_store, ctx)
        return {
            "values": public,
            "next": list(getattr(snapshot, "next", []) or []),
            "checkpoint": {"thread_id": thread_id},
            "metadata": {"plantId": parsed["plant_id"]},
        }

    @app.get("/threads/{thread_id}/presentations")
    async def thread_presentations(
        thread_id: str, answer_id: str, principal: Principal = principal_dependency
    ) -> list[dict[str, Any]]:
        parsed = _owned_thread(thread_id, principal)
        if app.state.artifact_store is None:
            return []
        plant = resolve_plant(settings, parsed["plant_id"])
        ctx = AgentRuntimeContext(
            principal.user_id, plant.plant_id, plant.timezone, conversation_id=thread_id
        )
        return await events_for_answer(app.state.artifact_store, ctx, answer_id)

    @app.post("/threads/{thread_id}/history")
    def thread_history(
        thread_id: str,
        body: HistoryBody | None = None,
        principal: Principal = principal_dependency,
    ) -> list[dict[str, Any]]:
        _owned_thread(thread_id, principal)
        return []

    @app.get("/threads/{thread_id}/usage")
    def thread_usage(thread_id: str, principal: Principal = principal_dependency) -> dict[str, Any]:
        parsed = _owned_thread(thread_id, principal)
        plant = resolve_plant(settings, parsed["plant_id"])
        guard = app.state.usage_guard
        if guard is None:
            raise HTTPException(status_code=503, detail="usage service unavailable")
        return cast(
            dict[str, Any],
            guard.status(
                AgentRuntimeContext(
                    user_id=principal.user_id,
                    plant_id=plant.plant_id,
                    timezone=plant.timezone,
                )
            ),
        )

    async def _completed_answer_ids(thread_id: str) -> set[str]:
        snapshot = await get_runner().aget_state({"configurable": {"thread_id": thread_id}})
        messages = (getattr(snapshot, "values", {}) or {}).get("messages", [])
        ids: set[str] = set()
        last: Any = None
        for message in messages:
            if getattr(message, "type", None) == "human":
                if (
                    getattr(last, "type", None) == "ai"
                    and getattr(last, "content", None)
                    and not getattr(last, "tool_calls", None)
                    and getattr(last, "id", None)
                ):
                    ids.add(last.id)
                last = None
            else:
                last = message
        if (
            getattr(last, "type", None) == "ai"
            and getattr(last, "content", None)
            and not getattr(last, "tool_calls", None)
            and getattr(last, "id", None)
        ):
            ids.add(last.id)
        return ids

    async def _answer_aliases(thread_id: str, principal: Principal) -> dict[str, str]:
        parsed = _owned_thread(thread_id, principal)
        plant = resolve_plant(settings, parsed["plant_id"])
        ctx = AgentRuntimeContext(
            principal.user_id, plant.plant_id, plant.timezone, conversation_id=thread_id
        )
        result = {mid: mid for mid in await _completed_answer_ids(thread_id)}
        for answer in await manifests(app.state.artifact_store, ctx):
            aliases = [
                answer["answer_id"],
                *[b["message_id"] for b in answer["blocks"] if b["kind"] == "text"],
            ]
            for alias in aliases:
                result.pop(alias, None)
                if answer["status"] == "COMPLETE":
                    result[alias] = answer["answer_id"]
        return result

    @app.get("/threads/{thread_id}/messages/{message_id}/trace")
    async def answer_trace(
        thread_id: str, message_id: str, principal: Principal = principal_dependency
    ) -> dict[str, str | None]:
        _owned_thread(thread_id, principal)
        aliases = await _answer_aliases(thread_id, principal)
        if message_id not in aliases:
            raise HTTPException(status_code=404, detail="assistant message not found")
        reference = app.state.thread_registry.answer_run(
            principal.user_id, thread_id, aliases[message_id]
        )
        if reference is None:
            raise HTTPException(status_code=404, detail="trace association unavailable")
        return cast(dict[str, str | None], reference)

    @app.get("/threads/{thread_id}/feedback")
    async def thread_feedback(
        thread_id: str, principal: Principal = principal_dependency
    ) -> list[dict[str, Any]]:
        _owned_thread(thread_id, principal)
        aliases = await _answer_aliases(thread_id, principal)
        records = app.state.thread_registry.feedback_for(principal.user_id, thread_id)
        merged: dict[str, dict[str, Any]] = {}
        # Legacy evaluations map to their owning answer. Explicit answer-level
        # feedback wins regardless of legacy timestamps.
        for record in sorted(
            records, key=lambda r: r["assistant_message_id"].startswith("answer_")
        ):
            original = record["assistant_message_id"]
            if original not in aliases:
                continue
            key = aliases[original]
            merged[key] = {**record, "assistant_message_id": key}
        return list(merged.values())

    @app.get("/threads/{thread_id}/messages/{message_id}/feedback-sync")
    async def feedback_sync_status(
        thread_id: str, message_id: str, principal: Principal = principal_dependency
    ) -> dict[str, Any]:
        aliases = await _answer_aliases(thread_id, principal)
        if message_id not in aliases:
            raise HTTPException(status_code=404, detail="assistant message not found")
        status = app.state.thread_registry.feedback_sync_status(
            principal.user_id, thread_id, aliases[message_id]
        )
        if status is None:
            raise HTTPException(status_code=404, detail="feedback sync record not found")
        return cast(dict[str, Any], status)

    @app.post("/threads/{thread_id}/messages/{message_id}/feedback-sync/retry")
    async def retry_feedback_sync(
        thread_id: str, message_id: str, principal: Principal = principal_dependency
    ) -> dict[str, bool]:
        aliases = await _answer_aliases(thread_id, principal)
        if message_id not in aliases:
            raise HTTPException(status_code=404, detail="assistant message not found")
        retried = app.state.thread_registry.retry_feedback_sync(
            principal.user_id, thread_id, aliases[message_id]
        )
        if not retried:
            raise HTTPException(status_code=409, detail="no associated failed sync to retry")
        return {"queued": True}

    @app.put("/threads/{thread_id}/messages/{message_id}/feedback")
    async def put_feedback(
        thread_id: str,
        message_id: str,
        body: FeedbackBody,
        principal: Principal = principal_dependency,
    ) -> dict[str, str]:
        _owned_thread(thread_id, principal)
        if app.state.thread_registry.run_active(thread_id):
            raise HTTPException(status_code=409, detail="run still active")
        if body.rating not in {"up", "down"}:
            raise HTTPException(status_code=422, detail="rating must be up or down")
        if body.comment and (len(body.comment) > 300 or body.rating != "down"):
            raise HTTPException(status_code=422, detail="invalid comment")
        aliases = await _answer_aliases(thread_id, principal)
        if message_id not in aliases:
            raise HTTPException(status_code=404, detail="assistant message not found")
        message_id = aliases[message_id]
        comment = body.comment or None
        app.state.thread_registry.put_feedback(
            principal.user_id, thread_id, message_id, body.rating, comment
        )
        return {"rating": body.rating}

    @app.delete("/threads/{thread_id}/messages/{message_id}/feedback")
    async def delete_feedback(
        thread_id: str,
        message_id: str,
        principal: Principal = principal_dependency,
    ) -> dict[str, bool]:
        _owned_thread(thread_id, principal)
        if app.state.thread_registry.run_active(thread_id):
            raise HTTPException(status_code=409, detail="run still active")
        aliases = await _answer_aliases(thread_id, principal)
        if message_id not in aliases:
            raise HTTPException(status_code=404, detail="assistant message not found")
        message_id = aliases[message_id]
        for alias, target in aliases.items():
            if target == message_id:
                app.state.thread_registry.delete_feedback(principal.user_id, thread_id, alias)
        return {"deleted": True}

    @app.get("/threads/{thread_id}/model-observations")
    def model_observations(
        thread_id: str,
        principal: Principal = principal_dependency,
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0),
        turn_id: str | None = None,
    ) -> dict[str, Any]:
        _owned_thread(thread_id, principal)
        if not settings.model_observation_enabled:
            return {"schema_version": 1, "enabled": False, "turns": []}
        try:
            turns = app.state.observation_store.read(thread_id, limit + 1, offset, turn_id)
            return {
                "schema_version": 1,
                "enabled": True,
                "summary_mode": settings.reasoning_summary,
                "input_snapshot_enabled": settings.model_observation_input_snapshot_enabled,
                "turns": turns[:limit],
                "next_offset": offset + limit if len(turns) > limit else None,
            }
        except Exception:  # noqa: BLE001
            _LOG.warning("Model observation retrieval unavailable")
            return {"schema_version": 1, "enabled": True, "unavailable": True, "turns": []}

    @app.post("/threads/{thread_id}/runs/stream")
    async def runs_stream(
        thread_id: str,
        body: RunStreamBody,
        principal: Principal = principal_dependency,
    ) -> StreamingResponse:
        parsed = _owned_thread(thread_id, principal)
        plant = resolve_plant(settings, parsed["plant_id"])
        if thread_id in app.state.active_runs.active_thread_ids():
            raise HTTPException(status_code=409, detail="run already active")
        user_messages = body.input.get("messages")
        if (
            not isinstance(user_messages, list)
            or len(user_messages) != 1
            or not isinstance(user_messages[0], dict)
            or set(user_messages[0]) - {"type", "content", "id"}
            or user_messages[0].get("type") not in {"human", "user"}
            or not isinstance(user_messages[0].get("content"), str)
        ):
            raise HTTPException(status_code=422, detail="one plain-text human message is required")
        user_text = user_messages[0]["content"]
        if not user_text.strip():
            raise HTTPException(status_code=422, detail="message must not be blank")
        if len(user_text) > 2000:
            raise HTTPException(status_code=413, detail="message exceeds 2000 characters")
        observation_start = time.perf_counter()
        lease_id = uuid.uuid4().hex
        if not app.state.thread_registry.claim_run(thread_id, lease_id):
            raise HTTPException(status_code=409, detail="run already active")

        # Server-side context injection — the model-invisible boundary (D4).
        ctx = AgentRuntimeContext(
            user_id=principal.user_id,
            plant_id=plant.plant_id,
            timezone=plant.timezone,
            conversation_id=thread_id,
        )
        run_config: dict[str, Any] = {
            "configurable": {"thread_id": thread_id},
            "metadata": {
                **trusted_trace_metadata,
                "wattweave_traffic_source": settings.trace_traffic_source,
                "wattweave_entrypoint": "http_chat",
                "wattweave_trace_role": "conversation_turn",
            },
        }
        admission = None
        if app.state.usage_guard is not None:
            request_id = ((body.config or {}).get("configurable") or {}).get("request_id")
            if not isinstance(request_id, str) or not request_id:
                app.state.thread_registry.release_run(thread_id, lease_id)
                raise HTTPException(
                    status_code=422, detail="config.configurable.request_id is required"
                )
            try:
                admission = app.state.usage_guard.admit(ctx, request_id)
            except Exception:
                app.state.thread_registry.release_run(thread_id, lease_id)
                raise
            if admission.ticket is None:
                result = admission.result
                if result.code == "OK" and result.response is not None:
                    app.state.thread_registry.release_run(thread_id, lease_id)
                    events = result.response.get("events", [])
                    return StreamingResponse(
                        (encode_event(name, data) for name, data in events),
                        media_type="text/event-stream",
                    )
                status = 409 if result.code == "IN_PROGRESS" else 429
                message = _usage_message(result.code)
                if result.retry_at and result.code in {
                    "RATE_LIMITED",
                    "MONTHLY_LIMITED",
                    "COST_LIMITED",
                }:
                    local_retry = result.retry_at.astimezone(ZoneInfo(plant.timezone))
                    message += f"将于 {local_retry:%Y-%m-%d %H:%M} 恢复。"
                app.state.thread_registry.release_run(thread_id, lease_id)
                raise HTTPException(
                    status_code=status,
                    detail={
                        "code": result.code,
                        "message": message,
                        "retryAt": result.retry_at.isoformat() if result.retry_at else None,
                    },
                )
        try:
            await app.state.title_tasks.start(thread_id, user_text, ctx)
        except asyncio.CancelledError:
            try:
                if admission is not None and admission.ticket is not None:
                    await asyncio.to_thread(
                        app.state.usage_guard.finish,
                        admission.ticket,
                        ModelUsage(),
                        None,
                        success=False,
                    )
            finally:
                app.state.thread_registry.release_run(thread_id, lease_id)
            raise
        except Exception:  # metadata must not prevent an admitted chat
            _LOG.warning("Title dispatch failed")
        ctx = ctx.for_turn(clock)
        payload = {"messages": [{"type": "human", "content": user_text}]}
        requested_modes = set(body.stream_mode or ["messages", "values"])
        observation: ModelObservationCollector | None = None
        observation_turn: dict[str, Any] = {}
        if settings.model_observation_enabled:
            from wattweave_energy_agent.agent import _load_system_prompt
            from wattweave_energy_agent.middleware.current_time import render_current_date_layer

            turn_id = uuid.uuid4().hex
            observation_turn = {
                "turn_id": turn_id,
                "request_id": ((body.config or {}).get("configurable") or {}).get("request_id")
                or turn_id,
                "status": "running",
            }
            fragments = {}
            try:
                fragments = {
                    "base_prompt": _load_system_prompt(settings.system_prompt_path),
                    "knowledge_index": _load_system_prompt(
                        settings.system_prompt_path.parent / "knowledge-index.md"
                    ),
                    "plant_time": render_current_date_layer(str(ctx.turn_date), ctx.timezone),
                }
            except Exception:  # noqa: BLE001
                _LOG.warning("Model observation system provenance unavailable")
            try:
                mounts = tuple(
                    f"/{p.name}/"
                    for p in settings.fs_root.iterdir()
                    if p.is_dir() and (p / "SKILL.md").is_file()
                ) + ("/shared/",)
            except OSError:
                mounts = ()
                _LOG.warning("Model observation filesystem provenance unavailable")
            observation = ModelObservationCollector(
                summary_requested=settings.reasoning_summary != "off",
                input_snapshot=settings.model_observation_input_snapshot_enabled,
                system_fragments=fragments,
                reference_mounts=mounts,
                turn_start=observation_start,
                tokenizer_cache_dir=settings.tokenizer_cache_dir,
                save=lambda call: app.state.observation_store.save_call(turn_id, call),
            )
            try:
                app.state.observation_store.save_turn(thread_id, observation_turn)
            except Exception:  # noqa: BLE001
                observation.incomplete = True
                _LOG.warning("Model observation turn persistence incomplete")

        async def event_stream() -> AsyncIterator[str]:
            async def renew_lease() -> None:
                while True:
                    await asyncio.sleep(30)
                    await asyncio.to_thread(
                        app.state.thread_registry.renew_run, thread_id, lease_id
                    )

            task = asyncio.current_task()
            if task is not None:
                app.state.active_runs.start(thread_id, task)
            heartbeat = asyncio.create_task(renew_lease())
            usage = ModelUsage(max_output_tokens=settings.max_tokens)
            if admission is not None:
                run_config["callbacks"] = [usage]
            if observation is not None:
                run_config.setdefault("callbacks", []).append(observation)
            events: list[tuple[str, Any]] = []
            answer_ids: set[str] = set()
            root_run_id: str | None = None
            final_answer = False
            component_answer = False
            failed = False
            cancelled = False
            try:
                async for event, data in run_events(
                    get_runner(),
                    payload,
                    context=ctx,
                    run_config=run_config,
                    presentation_store=app.state.artifact_store,
                ):
                    if event == "metadata":
                        root_run_id = str(uuid.UUID(data["run_id"]))
                    if event == "values":
                        from wattweave_energy_agent.server.trace_correlation import (
                            current_answer_ids,
                        )

                        answer_ids.update(current_answer_ids(data))
                    if event == "error":
                        failed = True
                    if event == "custom" and data.get("status") == "READY":
                        component_answer = True
                    if event == "custom" and "custom" not in requested_modes:
                        continue
                    if event == "messages" and "messages" not in requested_modes:
                        continue
                    if event == "values":
                        data = _public_values(cast(dict[str, Any], data))
                    if event == "values":
                        messages = data.get("messages") or []
                        final_answer = component_answer or bool(
                            messages
                            and messages[-1].get("type") == "ai"
                            and messages[-1].get("content")
                        )
                    if event == "values" and "values" not in requested_modes:
                        continue
                    events.append((event, data))
                    yield encode_event(event, data)
            except (asyncio.CancelledError, GeneratorExit):
                failed = True
                cancelled = True
                if observation:
                    observation.finish("cancelled")
                raise
            finally:
                if root_run_id and answer_ids:
                    provider = (
                        "langsmith"
                        if settings.enable_tracing
                        and settings.tracing_provider == "langsmith"
                        and settings.langsmith_tracing
                        and settings.langsmith_api_key
                        else None
                    )
                    try:
                        app.state.thread_registry.link_answer_run(
                            thread_id, answer_ids, root_run_id, provider
                        )
                    except Exception:  # correlation failure must not fail chat or lease cleanup
                        _LOG.warning("Answer trace association persistence incomplete")
                if observation:
                    observation.finish("failed" if failed else "completed")
                    observation_turn.update(
                        status="cancelled" if cancelled else "failed" if failed else "completed",
                        turn_first_answer_ms=observation.turn_first_answer_ms,
                        turn_duration_ms=observation.turn_duration_ms,
                        incomplete=observation.incomplete,
                        by_purpose=observation.aggregates(),
                    )
                    try:
                        app.state.observation_store.save_turn(thread_id, observation_turn)
                    except Exception:  # noqa: BLE001
                        _LOG.warning("Model observation turn persistence incomplete")
                try:
                    if admission is not None and admission.ticket is not None:
                        app.state.usage_guard.finish(
                            admission.ticket,
                            usage,
                            {"events": events},
                            success=final_answer and not failed,
                        )
                    if final_answer and not failed:
                        app.state.thread_registry.complete(thread_id)
                finally:
                    heartbeat.cancel()
                    app.state.thread_registry.release_run(thread_id, lease_id)
                    app.state.active_runs.pop(thread_id)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/threads/{thread_id}/runs/{run_id}/cancel")
    def cancel_run(
        thread_id: str, run_id: str, principal: Principal = principal_dependency
    ) -> dict[str, bool]:
        _owned_thread(thread_id, principal)
        return {"canceled": app.state.active_runs.cancel(thread_id)}

    return app


def _usage_message(code: str) -> str:
    if code == "RATE_LIMITED":
        return "请求较为频繁，请稍后再试。"
    if code == "IN_PROGRESS":
        return "这个问题正在处理，请稍后查看结果。"
    if code == "COST_UNVERIFIED":
        return "AI 助手暂时不可用，请稍后再试。"
    return "当前家庭电站的 AI 助手使用量已达到本月合理使用上限。"
