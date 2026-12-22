"""A resumed trial receives only the exported conversation's Store files."""

from langgraph.store.memory import InMemoryStore

from wattweave_energy_agent.evaluation.suite.assets import digest, write_json
from wattweave_energy_agent.evaluation.suite.snapshots import restore_store


def test_restore_store_rebinds_files_to_new_namespace(tmp_path, monkeypatch) -> None:
    import wattweave_energy_agent.evaluation.suite.snapshots as snapshots

    source = tmp_path / "snapshot"
    source.mkdir()
    write_json(
        source / "store.json",
        [
            {
                "key": "/artifacts/large_tool_results/call-1",
                "value": {"content": "historical evidence", "encoding": "utf-8"},
            }
        ],
    )
    # Checkpoint codec is independently tested by real Suite resume tests.
    monkeypatch.setattr(snapshots, "decode_checkpoint", lambda _: {})
    write_json(
        source / "snapshot.json",
        {
            "schemaVersion": "1.0.0",
            "terminal": True,
            "store": "CONVERSATION_FILES_V1",
            "files": {"store.json": digest(source / "store.json")},
        },
    )
    write_json(source / "snapshot.receipt.json", {"hash": digest(source / "snapshot.json")})
    store = InMemoryStore()
    namespace = ("wattweave", "conversation-artifacts", "user", "plant", "new-trial")
    restore_store(source, store, namespace)
    assert (
        store.get(namespace, "/artifacts/large_tool_results/call-1").value["content"]
        == "historical evidence"
    )
    assert not store.search(("wattweave", "conversation-artifacts", "user", "plant", "other"))
    import pytest

    with pytest.raises(ValueError, match="fresh conversation"):
        restore_store(source, store, namespace)


def test_real_checkpoint_and_store_snapshot_restore_before_next_turn(tmp_path, monkeypatch) -> None:
    from datetime import UTC, datetime

    from langchain_core.messages import AIMessage, ToolMessage
    from langgraph.checkpoint.memory import MemorySaver

    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.agent import create_home_energy_agent
    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.context import (
        AgentRuntimeContext,
        artifact_namespace,
        thread_id_for,
    )
    from wattweave_energy_agent.evaluation.suite.snapshots import (
        export_snapshot,
        restore_checkpoint,
    )

    settings = Settings(_env_file=None, WATTWEAVE_AGENT_HARNESS_MODE="ANSWER_ONLY")
    source_ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="source")
    source_store, source_saver = InMemoryStore(), MemorySaver()
    model = FakeToolChatModel(messages=iter([AIMessage(content="first turn done")]))
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    source = create_home_energy_agent(
        settings=settings, store=source_store, checkpointer=source_saver
    )
    source.invoke({"messages": [{"role": "user", "content": "first"}]}, source_ctx)
    source_store.put(
        artifact_namespace(source_ctx),
        "/artifacts/evidence.txt",
        {
            "content": "historical evidence",
            "encoding": "utf-8",
        },
    )
    config = {"configurable": {"thread_id": thread_id_for(source_ctx)}}
    snapshot = tmp_path / "snapshot"
    export_snapshot(
        directory=snapshot,
        graph=source.agent,
        saver=source_saver,
        config=config,
        binding={"userId": "u", "plantId": "p", "timezone": "Asia/Shanghai"},
        clock=datetime(2026, 10, 3, tzinfo=UTC),
        turn_ids=["t1"],
        compatibility="test",
        skills=settings.fs_root,
        shared=settings.shared_root,
        database=None,
        history={"turns": []},
        store=source_store,
        namespace=artifact_namespace(source_ctx),
    )
    new_ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="resumed")
    new_store, new_saver = InMemoryStore(), MemorySaver()
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_file",
                            "args": {"file_path": "/artifacts/evidence.txt"},
                            "id": "read",
                        }
                    ],
                ),
                AIMessage(content="evidence recovered"),
            ]
        )
    )
    target = create_home_energy_agent(settings=settings, store=new_store, checkpointer=new_saver)
    target_config = {"configurable": {"thread_id": thread_id_for(new_ctx)}}
    restore_store(snapshot, new_store, artifact_namespace(new_ctx))
    restore_checkpoint(snapshot, graph=target.agent, saver=new_saver, config=target_config)
    target.invoke({"messages": [{"role": "user", "content": "read saved evidence"}]}, new_ctx)
    messages = target.agent.get_state(target_config).values["messages"]
    assert any(
        isinstance(m, ToolMessage) and "historical evidence" in str(m.content) for m in messages
    )
    assert not new_store.search(artifact_namespace(source_ctx))
