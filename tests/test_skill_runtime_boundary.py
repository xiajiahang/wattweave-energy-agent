"""Runtime discovery, reference reachability, and development isolation."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from deepagents.middleware.skills import SkillsMiddleware
from langgraph.store.memory import InMemoryStore

from wattweave_energy_agent.agent import _runtime_backend
from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def local_file_runtime(monkeypatch):
    store = InMemoryStore()
    ctx = AgentRuntimeContext("test", "plant", "Asia/Shanghai", conversation_id="test")
    monkeypatch.setattr("deepagents.backends.store.get_store", lambda: store)
    monkeypatch.setattr(
        "deepagents.backends.store.get_runtime", lambda: SimpleNamespace(context=ctx)
    )


def test_middleware_discovers_only_specialist_skills() -> None:
    settings = Settings(_env_file=None)
    backend = _runtime_backend(settings)
    middleware = SkillsMiddleware(backend=backend, sources=[str(settings.skills_dir)])
    result = middleware.before_agent({}, SimpleNamespace(), {})
    assert result is not None
    assert not result.get("skills_load_errors")
    skills = result["skills_metadata"]
    assert {skill["name"] for skill in skills} == {
        "home-energy-analysis", "home-energy-advice"
    }
    for skill in skills:
        assert backend.read(skill["path"]).error is None


def test_runtime_mounts_use_configured_roots_without_exposing_parent(tmp_path: Path) -> None:
    skill_root, shared_root = tmp_path / "methods", tmp_path / "common"
    skill_root.mkdir()
    shared_root.mkdir()
    (skill_root / "method").mkdir()
    (skill_root / "method/SKILL.md").write_text("method")
    (skill_root / "method/private.md").write_text("method")
    (shared_root / "reference.md").write_text("common knowledge")
    (tmp_path / "development.md").write_text("not runtime context")
    backend = _runtime_backend(Settings(
        _env_file=None, WATTWEAVE_AGENT_FS_ROOT=skill_root, WATTWEAVE_AGENT_SHARED_ROOT=shared_root,
    ))
    assert backend.read("/method/private.md").error is None
    assert backend.read("/shared/reference.md").error is None
    assert backend.read("/development.md").error is not None
    assert backend.read("/shared/development.md").error is not None


def test_default_filesystem_blocks_development_assets_and_retired_entries() -> None:
    settings = Settings(_env_file=None)
    backend = _runtime_backend(settings)
    assert settings.fs_root == Path("skills")
    assert settings.skills_dir == Path("/")
    for path in (
        "/AGENTS.md", "/docs/design/agent-design.md", "/evals/home-energy-plant/README.md",
        "/home-energy-plant/CHANGELOG.md", "/home-energy-plant/SKILL.md",
        "/home-energy-plant/assets/intent-schema.json",
        "/home-energy-plant/references/runtime/goal-understanding.md",
        "/home-energy-plant/references/runtime/diagnosis-tool.md",
        "/home-energy-plant/references/reasoning/battery-behavior.md",
        "/home-energy-plant/playbooks/ess-not-charging.md",
    ):
        assert backend.read(path).error is not None, path
    assert backend.read("/../docs/design/agent-design.md").error is not None
    with pytest.raises(ValueError, match="(Path traversal|Invalid path)"):
        backend.read("/shared/../docs/design/agent-design.md")
    assert not (ROOT / "skills/home-energy-plant").exists()
    assert backend.read("/home-energy-plant/references/knowledge/home-energy-system.md").error
    shared = backend.read("/shared/home-energy/references/knowledge/home-energy-system.md")
    assert shared.error is None


def test_resident_index_exposes_all_knowledge_without_loading_a_skill() -> None:
    backend = _runtime_backend(Settings(_env_file=None))
    index = (ROOT / "agents/home-energy-agent/knowledge-index.md").read_text()
    paths = re.findall(r"`(/[^`]+\.md)`", index)
    assert len(paths) == 7
    for path in paths:
        result = backend.read(path)
        assert result.error is None, path
        assert result.file_data and result.file_data["content"].strip()


def test_all_runtime_markdown_resource_links_resolve_within_model_root() -> None:
    backend = _runtime_backend(Settings(_env_file=None))
    sources = [*(ROOT / "skills").rglob("*.md"), *(ROOT / "shared").rglob("*.md")]
    for source in sources:
        for target in re.findall(r"\[[^]]+\]\(([^)]+)\)", source.read_text()):
            if "://" in target or target.startswith("#"):
                continue
            target = target.split("#", 1)[0]
            if not target.startswith("/"):
                path = (source.parent / target).resolve()
                root = ROOT / "skills" if source.is_relative_to(ROOT / "skills") else ROOT
                target = "/" + path.relative_to(root).as_posix()
            assert backend.read(target).error is None, (source, target)
