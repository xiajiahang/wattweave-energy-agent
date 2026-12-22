"""Project documentation ownership and navigation checks."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_all_project_documentation_local_links_resolve() -> None:
    documents = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.zh-CN.md",
        REPO_ROOT / "CONTRIBUTING.zh-CN.md",
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "CONTRIBUTING.md",
    )
    missing: list[str] = []

    for source in documents:
        content = source.read_text(encoding="utf-8")
        targets = re.findall(r"\[[^]]+\]\(([^)]+)\)", content)
        targets.extend(re.findall(r'src="([^"]+)"', content))
        for target in targets:
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            relative_path = target.split("#", 1)[0]
            if relative_path and not (source.parent / relative_path).resolve().exists():
                missing.append(f"{source.relative_to(REPO_ROOT)} -> {target}")

    assert missing == []
