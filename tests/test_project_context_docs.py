"""Project documentation ownership and navigation checks."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

ARCHIVED_DESIGNS = (
    "home-energy-agent-tool-contract-v3.md",
    "home-energy-agent-architecture-refactor.md",
    "home-energy-agent-architecture.md",
    "home-energy-agent-domain-skill-design.md",
    "home-energy-agent-intent-evidence-routing.md",
    "home-energy-agent-system-prompt.md",
    "home-energy-agent-knowledge-e2e-evaluation.md",
    "plant-scenario-data-tool-service-architecture.md",
    "wattweave-energy-agent-deepagents-architecture.md",
    "home-energy-agent-capability-map.md",
)

ARCHIVED_PLANS = (
    "2026-09-07-home-energy-plant-skill-rebuild.md",
    "2026-09-08-home-energy-agent-evaluation.md",
    "2026-09-08-home-energy-agent-evaluation.zn.md",
    "2026-09-08-plant-scenario-data-generator.md",
    "2026-09-08-plant-tool-service.md",
    "2026-09-15-home-energy-diagnostic-playbook-refinement.md",
    "2026-09-15-home-energy-runtime-layer-refinement.md",
    "2026-09-15-home-energy-tool-contract-v3.md",
    "2026-09-16-plant-tool-stack-v3-migration.md",
    "2026-09-18-aggregate-plant-diagnosis-tool.md",
    "2026-09-20-project-context-synchronization.md",
)


def test_agents_md_defines_the_repository_working_agreement() -> None:
    content = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")

    required_sections = (
        "## Read first",
        "## Repository boundaries",
        "## Runtime context versus development context",
        "## Working rules",
        "## Validation",
        "## Documentation synchronization",
        "## Preserved local state",
    )
    required_paths = (
        "docs/architecture/system-architecture.md",
        "docs/design/agent-design.md",
        "docs/design/project-context-index.md",
        "docs/requirements/home-energy-agent-prd.md",
        "agents/home-energy-agent/system-prompt.md",
        "skills/home-energy-analysis/SKILL.md",
        "skills/home-energy-advice/SKILL.md",
    )

    assert all(section in content for section in required_sections)
    assert all(path in content for path in required_paths)
    assert "development assets" in content
    assert "model context" in content
    assert "projects/" in content


def test_current_architecture_and_agent_design_are_navigable() -> None:
    architecture_path = REPO_ROOT / "docs/architecture/system-architecture.md"
    agent_design_path = REPO_ROOT / "docs/design/agent-design.md"

    architecture = architecture_path.read_text(encoding="utf-8")
    agent_design = agent_design_path.read_text(encoding="utf-8")

    assert "**Status:** Current" in architecture
    assert "**Status:** Current" in agent_design
    assert "../design/agent-design.md" in architecture
    assert "../architecture/system-architecture.md" in agent_design
    assert all(
        repository in architecture
        for repository in (
            "wattweave-energy-agent",
            "wattweave-plant-tool-service",
            "wattweave-plant-data-generator",
        )
    )


def test_current_project_entry_documents_local_links_resolve() -> None:
    documents = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs/architecture/system-architecture.md",
        REPO_ROOT / "docs/design/agent-design.md",
        REPO_ROOT / "docs/design/project-context-index.md",
    )
    missing: list[str] = []

    for source in documents:
        content = source.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^]]+\]\(([^)]+)\)", content):
            if "://" in target or target.startswith("#"):
                continue
            relative_path = target.split("#", 1)[0]
            if not (source.parent / relative_path).resolve().exists():
                missing.append(f"{source.relative_to(REPO_ROOT)} -> {target}")

    assert missing == []


def test_all_project_documentation_local_links_resolve() -> None:
    documents = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "AGENTS.md",
        *(REPO_ROOT / "docs").rglob("*.md"),
    )
    missing: list[str] = []

    for source in documents:
        content = source.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^]]+\]\(([^)]+)\)", content):
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            relative_path = target.split("#", 1)[0]
            if relative_path and not (source.parent / relative_path).resolve().exists():
                missing.append(f"{source.relative_to(REPO_ROOT)} -> {target}")

    assert missing == []


def test_project_context_index_tracks_runtime_asset_versions() -> None:
    context_index = (
        REPO_ROOT / "docs/design/project-context-index.md"
    ).read_text(encoding="utf-8")
    skills = list((REPO_ROOT / "skills").glob("*/SKILL.md"))
    assert len(skills) == 2
    prompt = (REPO_ROOT / "agents/home-energy-agent/system-prompt.md").read_text(
        encoding="utf-8"
    )
    tool_contract = json.loads(
        (REPO_ROOT / "shared/home-energy/assets/tool-schemas.json").read_text(
            encoding="utf-8"
        )
    )

    prompt_version = re.search(r"^Version: ([^\n]+)$", prompt, re.MULTILINE)
    assert prompt_version is not None
    for skill in skills:
        version = re.search(r'version: "([^"]+)"', skill.read_text())
        assert version is not None
        assert f"{skill.parent.name}@{version.group(1)}" in context_index
    for version in (
        prompt_version.group(1),
        tool_contract["version"],
    ):
        assert f"`{version}`" in context_index


def test_readme_routes_to_the_current_project_context() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    for target in (
        "AGENTS.md",
        "docs/architecture/system-architecture.md",
        "docs/design/agent-design.md",
        "docs/design/project-context-index.md",
    ):
        assert f"](./{target})" in readme


def test_superseded_records_are_excluded_from_distribution() -> None:
    for filename in ARCHIVED_DESIGNS:
        assert not (REPO_ROOT / "docs/design" / filename).exists()
        assert not (REPO_ROOT / "docs/archive/designs" / filename).exists()

    for filename in ARCHIVED_PLANS:
        assert not (REPO_ROOT / "docs/superpowers/plans" / filename).exists()
        assert not (REPO_ROOT / "docs/archive/plans" / filename).exists()

    remaining_plans = sorted(
        path.name
        for path in (REPO_ROOT / "docs/superpowers/plans").glob("*.md")
    )
    assert remaining_plans == []


def test_current_context_does_not_depend_on_superseded_designs() -> None:
    current_documents = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "docs/architecture/system-architecture.md",
        REPO_ROOT / "docs/design/agent-design.md",
        REPO_ROOT / "docs/design/project-context-index.md",
        REPO_ROOT / "docs/requirements/home-energy-agent-prd.md",
    )
    current_context = "\n".join(
        path.read_text(encoding="utf-8") for path in current_documents
    )

    for filename in ARCHIVED_DESIGNS:
        assert filename not in current_context

    assert "完整 App Context 注入" not in current_context
    assert "Tool Contract `3.0.0`" not in current_context
    assert "六个只读 Plant Tool" not in current_context


def test_design_directory_contains_only_current_design_assets() -> None:
    design_documents = sorted(
        path.relative_to(REPO_ROOT / "docs/design").as_posix()
        for path in (REPO_ROOT / "docs/design").rglob("*.md")
    )

    assert design_documents == [
        "agent-design.md",
        "eval-workbench.md",
        "home-energy-agent-skill-knowledge-architecture.md",
        "home-energy-agent-usage-cost-control.md",
        "mobile-chat-ui.md",
        "model-observability.md",
        "plant-tool-capability-architecture.md",
        "project-context-index.md",
        "tracing-observability.md",
        "ui-presentation-tools.md",
    ]


def test_diagnosis_workflows_are_code_owner_specifications() -> None:
    specification_root = REPO_ROOT / "docs/specifications/diagnostics"
    specifications = sorted(specification_root.glob("*.md"))
    assert [path.name for path in specifications] == [
        "ess-not-charging.md",
        "ess-not-discharging.md",
        "low-pv-generation.md",
        "unexpected-grid-export.md",
        "unexpected-grid-import.md",
    ]

    for specification in specifications:
        content = specification.read_text(encoding="utf-8")
        assert "## Ownership and invocation" in content
        assert "diagnose_plant_behavior" in content
        assert "The Agent" in content and "does not execute" in content
        assert "Playbook" not in content
        assert "executed as `PREDEFINED_WORKFLOW`" not in content

    skill_design = (
        REPO_ROOT / "docs/design/home-energy-agent-skill-knowledge-architecture.md"
    ).read_text(encoding="utf-8")
    context_index = (
        REPO_ROOT / "docs/design/project-context-index.md"
    ).read_text(encoding="utf-8")

    assert "diagnose_plant_behavior" in skill_design
    assert "Playbook" not in skill_design
    assert "../specifications/diagnostics/" in context_index
    assert "Capability Map 仍待" not in context_index
    assert "历史设计和完成计划仍待" not in context_index
