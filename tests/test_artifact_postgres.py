"""PostgreSQL persistence across a fresh process, in an isolated disposable schema."""

import os
import subprocess
import sys
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo


@pytest.mark.skipif(
    not os.environ.get("WATTWEAVE_TEST_DATABASE_URL"), reason="Explicit test database required"
)
def test_artifact_store_survives_process_restart_and_directory_cleanup() -> None:
    from deepagents.backends import StoreBackend
    from langgraph.store.postgres import PostgresStore
    from psycopg_pool import ConnectionPool

    from wattweave_energy_agent.server.storage import PostgresThreadStore

    url = os.environ["WATTWEAVE_TEST_DATABASE_URL"]
    schema = "artifact_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(url, options=f"-csearch_path={schema}")
    try:
        with PostgresStore.from_conn_string(scoped) as store:
            store.setup()
            backend = StoreBackend(
                store=store,
                namespace=lambda _: (
                    "wattweave",
                    "conversation-artifacts",
                    "u",
                    "p",
                    "chat",
                ),
            )
            assert backend.write("/artifacts/result.txt", "persistent evidence").error is None
        script = """
import os
from langgraph.store.postgres import PostgresStore
from deepagents.backends import StoreBackend
with PostgresStore.from_conn_string(os.environ["ARTIFACT_TEST_DSN"]) as store:
    backend = StoreBackend(store=store, namespace=lambda _: (
        "wattweave", "conversation-artifacts", "u", "p", "chat"))
    assert backend.read("/artifacts/result.txt").file_data["content"] == "persistent evidence"
    other = StoreBackend(store=store, namespace=lambda _: (
        "wattweave", "conversation-artifacts", "u", "p", "other"))
    assert other.read("/artifacts/result.txt").error
"""
        result = subprocess.run(  # noqa: S603 — fixed engineering script, no user input
            [sys.executable, "-c", script],
            env={
                **os.environ,
                "ARTIFACT_TEST_DSN": scoped,
            },
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 0, "Fresh-process artifact persistence failed"
        with ConnectionPool(scoped) as pool:
            directory = PostgresThreadStore(pool)
            directory.setup()
            directory.register("u", "p", "chat")
            directory.register("u", "p", "other")
            assert directory.claim_run("chat", "lease")
            assert not directory.begin_delete("u", "chat")
            directory.release_run("chat", "lease")
            assert directory.begin_delete("u", "chat")
            assert not directory.claim_run("chat", "new")
            assert directory.get("u", "chat").deleting
            assert [r.thread_id for r in directory.list_for("u")] == ["other"]
            assert directory.begin_delete("u", "chat")  # Retry retains the tombstone.
            directory.finish_delete("u", "chat")
            assert directory.get("u", "chat") is None
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.skipif(
    not os.environ.get("WATTWEAVE_TEST_DATABASE_URL"), reason="Explicit test database required"
)
def test_real_http_async_store_restart_and_delete(monkeypatch) -> None:
    import fakeredis
    from fastapi.testclient import TestClient
    from langchain_core.messages import AIMessage
    from langgraph.store.postgres import PostgresStore

    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace
    from wattweave_energy_agent.server.app import create_app
    from wattweave_energy_agent.usage_guard import UsageGuard

    url = os.environ["WATTWEAVE_TEST_DATABASE_URL"]
    schema = "artifact_http_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(url, options=f"-csearch_path={schema}")
    settings = Settings(
        _env_file=None,
        WATTWEAVE_AGENT_DATABASE_URL=scoped,
        WATTWEAVE_AGENT_HARNESS_MODE="ANSWER_ONLY",
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN="test-token",  # noqa: S106
        WATTWEAVE_AGENT_DEV_USER_ID="u1",
        ENABLE_TRACING=False,
    )
    auth = {"Authorization": "Bearer test-token"}
    try:
        first_model = FakeToolChatModel(
            messages=iter([AIMessage(content="first")]), disable_streaming=True
        )
        monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: first_model)
        app = create_app(settings=settings, usage_guard=UsageGuard(fakeredis.FakeRedis()))
        with TestClient(app) as client:
            thread = client.post(
                "/threads", json={"metadata": {"plantId": "plant_demo"}}, headers=auth
            ).json()["thread_id"]
            result = client.post(
                f"/threads/{thread}/runs/stream",
                json={
                    "input": {"messages": [{"type": "human", "content": "first"}]},
                    "config": {"configurable": {"request_id": "first-request"}},
                },
                headers=auth,
            )
            assert result.status_code == 200 and '"event": "error"' not in result.text
        ctx = AgentRuntimeContext("u1", "plant_demo", "Asia/Shanghai", conversation_id=thread)
        with PostgresStore.from_conn_string(scoped) as store:
            store.put(
                artifact_namespace(ctx),
                "/artifacts/result.txt",
                {
                    "content": "persistent HTTP evidence",
                    "encoding": "utf-8",
                },
            )
        second_model = FakeToolChatModel(
            disable_streaming=True,
            messages=iter(
                [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "read_file",
                                "args": {"file_path": "/artifacts/result.txt"},
                                "id": "read",
                            }
                        ],
                    ),
                    AIMessage(content="recovered"),
                ]
            ),
        )
        monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: second_model)
        restarted = create_app(settings=settings, usage_guard=UsageGuard(fakeredis.FakeRedis()))
        with TestClient(restarted) as client:
            result = client.post(
                f"/threads/{thread}/runs/stream",
                json={
                    "input": {"messages": [{"type": "human", "content": "read evidence"}]},
                    "config": {"configurable": {"request_id": "second-request"}},
                },
                headers=auth,
            )
            assert result.status_code == 200 and "event: error" not in result.text, result.text
            state = client.get(f"/threads/{thread}/state", headers=auth).json()
            assert any("persistent HTTP evidence" in str(m) for m in state["values"]["messages"]), (
                repr(state["values"]["messages"])
            )
            assert client.delete(f"/threads/{thread}", headers=auth).status_code == 200
            assert client.get(f"/threads/{thread}/state", headers=auth).status_code == 404
        with PostgresStore.from_conn_string(scoped) as store:
            assert not store.search(artifact_namespace(ctx))
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.skipif(
    not os.environ.get("WATTWEAVE_TEST_DATABASE_URL"), reason="Explicit test database required"
)
def test_presentation_snapshots_survive_fresh_process_without_plant_queries() -> None:
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.store.postgres import PostgresStore

    from tests.test_presentation import soc_data
    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.presentation.contracts import project
    from wattweave_energy_agent.presentation.lifecycle import build_manifest, event_base
    from wattweave_energy_agent.presentation.storage import KINDS, finish, namespace, wrap_result

    schema = "presentation_test_" + uuid4().hex
    url = os.environ["WATTWEAVE_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(url, options=f"-csearch_path={schema}")
    try:
        ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="chat")
        with PostgresStore.from_conn_string(scoped) as store:
            store.setup()
            wrapped = wrap_result(store, ctx, "get_plant_timeseries", soc_data(), "query")
            assert "result_ref" in wrapped["presentation"]
            manifest = build_manifest(
                [
                    HumanMessage(id="h", content="昨晚变化"),
                    AIMessage(
                        id="a",
                        content="",
                        tool_calls=[dict(name="present_energy_trend", args={}, id="present")],
                    ),
                ]
            )
            assert manifest
            block = manifest["blocks"][0]
            payload = project(
                "present_energy_trend", soc_data(), dict(series=[dict(metric="batterySoc")]), "zh"
            )
            event = {
                **event_base(manifest, block),
                "status": "READY",
                "revision": 2,
                "payload": payload,
            }
            store.put(namespace(ctx, KINDS[2]), manifest["answer_id"], manifest)
            store.put(namespace(ctx, KINDS[1]), block["block_id"], {"version": 1, "event": event})
            finish(store, ctx, manifest["answer_id"], "COMPLETE")
        script = """
import asyncio, os
from langgraph.store.postgres.aio import AsyncPostgresStore
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.presentation.storage import (
    manifests, events_for_answer, namespace, KINDS,
)
from wattweave_energy_agent.artifacts import delete_conversation_artifacts
async def verify():
    async with AsyncPostgresStore.from_conn_string(os.environ['PRESENTATION_TEST_DSN']) as store:
        ctx=AgentRuntimeContext('u','p','Asia/Shanghai',conversation_id='chat')
        answers=await manifests(store,ctx)
        assert len(answers)==1 and answers[0]['status']=='COMPLETE'
        events=await events_for_answer(store,ctx,answers[0]['answer_id'])
        assert len(events)==1
        assert [p['value'] for p in events[0]['payload']['series'][0]['points']]==[80,55,40]
        other=AgentRuntimeContext('u','p','Asia/Shanghai',conversation_id='other')
        assert await events_for_answer(store,other,answers[0]['answer_id'])==[]
        await delete_conversation_artifacts(store,ctx)
        assert not await manifests(store,ctx)
        for kind in KINDS: assert not await store.asearch(namespace(ctx,kind))
asyncio.run(verify())
"""
        completed = subprocess.run(  # noqa: S603 -- fixed isolated engineering script
            [sys.executable, "-c", script],
            env={**os.environ, "PRESENTATION_TEST_DSN": scoped},
            capture_output=True,
            timeout=30,
        )
        assert completed.returncode == 0, "Fresh-process presentation recovery failed"
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
