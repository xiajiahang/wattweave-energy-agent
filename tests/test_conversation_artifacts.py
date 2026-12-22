"""Conversation files are isolated; model reads and framework writes are separate."""

from pathlib import Path
from types import SimpleNamespace

from langgraph.store.memory import InMemoryStore

from wattweave_energy_agent.agent import _runtime_backend
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace


def test_conversation_identity_survives_turn_and_scopes_namespace() -> None:
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="chat-a")
    assert ctx.for_turn().conversation_id == "chat-a"
    assert artifact_namespace(ctx) == ("wattweave", "conversation-artifacts", "u", "p", "chat-a")


def test_framework_default_writes_go_to_store_not_shared_files(
    monkeypatch,
    tmp_path: Path,
) -> None:
    skills, shared = tmp_path / "skills", tmp_path / "shared"
    (skills / "method").mkdir(parents=True)
    shared.mkdir()
    (skills / "method/SKILL.md").write_text("method")
    (shared / "knowledge.md").write_text("knowledge")
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="a")
    store = InMemoryStore()
    monkeypatch.setattr(
        "deepagents.backends.store.get_runtime",
        lambda: SimpleNamespace(
            context=ctx,
            store=store,
        ),
    )
    monkeypatch.setattr("deepagents.backends.store.get_store", lambda: store)
    backend = _runtime_backend(
        Settings(_env_file=None, WATTWEAVE_AGENT_FS_ROOT=skills, WATTWEAVE_AGENT_SHARED_ROOT=shared)
    )
    assert backend.artifacts_root == "/artifacts"
    assert backend.write("/artifacts/large_tool_results/call-1", "evidence").error is None
    assert backend.write("/scratch.txt", "scratch").error is None
    assert not (skills / "artifacts").exists()
    assert backend.read("/method/SKILL.md").error is None
    assert backend.read("/shared/knowledge.md").error is None
    other = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="b")
    monkeypatch.setattr(
        "deepagents.backends.store.get_runtime",
        lambda: SimpleNamespace(
            context=other,
            store=store,
        ),
    )
    assert backend.read("/artifacts/large_tool_results/call-1").error is not None
    assert backend.read("/scratch.txt").error is not None


def test_model_cannot_write_but_large_result_is_saved_and_read(monkeypatch) -> None:
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.tools import tool

    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.agent import create_home_energy_agent

    evidence = "framework evidence\n" * 100

    @tool
    def get_current_time() -> str:
        """Return a deliberately large engineering result."""
        return evidence

    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "get_current_time",
                            "args": {},
                            "id": "large-1",
                        }
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_file",
                            "args": {
                                "file_path": "/artifacts/large_tool_results/large-1",
                                "limit": 1,
                            },
                            "id": "read-1",
                        }
                    ],
                ),
                AIMessage(content="done"),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    monkeypatch.setattr(
        "wattweave_energy_agent.agent.build_current_time_tool", lambda _: get_current_time
    )
    store = InMemoryStore()
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="large-chat")
    handle = create_home_energy_agent(
        settings=Settings(
            _env_file=None, WATTWEAVE_AGENT_HARNESS_MODE="ANSWER_ONLY",
            WATTWEAVE_AGENT_TOOL_TOKEN_LIMIT_BEFORE_EVICT=32,
        ),
        store=store,
    )
    # Keep rapid synthetic offload steps from queueing dependent async checkpoint writes.
    handle.agent.invoke(
        {"messages": [{"role": "user", "content": "read the evidence"}]},
        context=ctx.for_turn(),
        config={"configurable": {"thread_id": "plant:p:user:u:conversation:large-chat"}},
        durability="sync",
    )
    assert {"ls", "glob", "grep", "read_file"} <= set(model.bound_tools)
    assert not {"write_file", "edit_file", "delete", "execute"} & set(model.bound_tools)
    item = store.get(artifact_namespace(ctx), "/artifacts/large_tool_results/large-1")
    assert item is not None and item.value["content"] == evidence
    state = handle.agent.get_state(
        {
            "configurable": {
                "thread_id": "plant:p:user:u:conversation:large-chat",
            }
        }
    )
    replies = [m for m in state.values["messages"] if isinstance(m, ToolMessage)]
    assert "/artifacts/large_tool_results/large-1" in str(replies[0].content)
    assert replies[1].status == "success" and "framework evidence" in str(replies[1].content)


def test_summary_transcript_appends_in_same_session_and_failed_write_has_no_reference() -> None:
    from deepagents.backends import StoreBackend
    from deepagents.backends.protocol import WriteResult
    from deepagents.middleware._message_eviction import _offload_tool_message_content
    from deepagents.middleware.summarization import SummarizationMiddleware
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langchain_core.messages import HumanMessage, ToolMessage

    store = InMemoryStore()
    backend = StoreBackend(store=store, namespace=lambda _: ("test", "chat"))
    from deepagents.backends import CompositeBackend

    composite = CompositeBackend(default=backend, routes={}, artifacts_root="/artifacts")
    middleware = SummarizationMiddleware(
        model=FakeListChatModel(responses=["summary"]), backend=composite
    )
    session = middleware._get_session_id({})
    # The persisted key is framework-owned; use its public state-schema field name.
    from deepagents.middleware.summarization import SUMMARIZATION_SESSION_ID_KEY

    state = {SUMMARIZATION_SESSION_ID_KEY: session}
    assert middleware._get_session_id(state) == session
    path = middleware._offload_to_backend(composite, [HumanMessage(content="first")], session)
    assert path == f"/artifacts/conversation_history/{session}.md"
    assert (
        middleware._offload_to_backend(
            composite,
            [HumanMessage(content="second")],
            session,
        )
        == path
    )
    assert "first" in backend.read(path).file_data["content"]
    assert "second" in backend.read(path).file_data["content"]

    class FailedBackend(StoreBackend):
        def write(self, file_path, content):
            return WriteResult(error="storage unavailable")

    failed = FailedBackend(store=store, namespace=lambda _: ("test", "failed"))
    assert (
        _offload_tool_message_content(
            ToolMessage(content="large", tool_call_id="bad"),
            "large",
            failed,
            "/artifacts/large_tool_results",
        )
        is None
    )
    assert (
        middleware._offload_to_backend(
            failed,
            [HumanMessage(content="not saved")],
            "failed",
        )
        is None
    )


def test_forced_model_write_cannot_modify_shared_or_artifact_content(monkeypatch, tmp_path) -> None:
    from langchain_core.messages import AIMessage

    from tests.conftest import FakeToolChatModel
    from wattweave_energy_agent.agent import create_home_energy_agent

    skills, shared = tmp_path / "skills", tmp_path / "shared"
    (skills / "method").mkdir(parents=True)
    shared.mkdir()
    (skills / "method/SKILL.md").write_text("---\nname: method\ndescription: test\n---\nmethod")
    original = shared / "knowledge.md"
    original.write_text("original knowledge")
    ctx = AgentRuntimeContext("u", "p", "Asia/Shanghai", conversation_id="chat")
    store = InMemoryStore()
    store.put(
        artifact_namespace(ctx),
        "/artifacts/evidence.txt",
        {
            "content": "original evidence",
            "encoding": "utf-8",
        },
    )
    model = FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {
                                "file_path": "/shared/knowledge.md",
                                "content": "changed",
                            },
                            "id": "write-shared",
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "file_path": "/artifacts/evidence.txt",
                                "content": "changed",
                            },
                            "id": "write-artifact",
                        },
                    ],
                ),
                AIMessage(content="done"),
            ]
        )
    )
    monkeypatch.setattr("wattweave_energy_agent.agent._build_model", lambda _: model)
    settings = Settings(
        _env_file=None,
        WATTWEAVE_AGENT_HARNESS_MODE="ANSWER_ONLY",
        WATTWEAVE_AGENT_FS_ROOT=skills,
        WATTWEAVE_AGENT_SHARED_ROOT=shared,
    )
    handle = create_home_energy_agent(settings=settings, store=store)
    handle.invoke({"messages": [{"role": "user", "content": "test"}]}, ctx)
    assert original.read_text() == "original knowledge"
    assert (
        store.get(artifact_namespace(ctx), "/artifacts/evidence.txt").value["content"]
        == "original evidence"
    )
