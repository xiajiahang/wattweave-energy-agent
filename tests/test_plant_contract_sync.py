from __future__ import annotations

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from scripts.sync_plant_contracts import sync_contracts

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_SKILL = REPO_ROOT / "shared" / "home-energy"


@pytest.mark.parametrize("source_flag", ["--source-package", "--source-skill"])
def test_sync_cli_exports_current_shared_contract(tmp_path: Path, source_flag: str) -> None:
    result = subprocess.run(  # noqa: S603
        [
            sys.executable, str(REPO_ROOT / "scripts/sync_plant_contracts.py"),
            source_flag, str(SOURCE_SKILL), "--target-contract", str(tmp_path / "export"),
            "--profile", "machine",
        ],
        check=True, capture_output=True, text=True,
    )
    assert json.loads(result.stdout)["contractVersion"] == "9.0.0"
    assert (tmp_path / "export/assets/tool-schemas.json").read_bytes() == (
        SOURCE_SKILL / "assets/tool-schemas.json"
    ).read_bytes()


def test_historical_runtime_source_keeps_its_optional_entry(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "assets").mkdir(parents=True)
    (source / "references").mkdir()
    (source / "assets/tool-schemas.json").write_text('{"version":"legacy"}')
    (source / "SKILL.md").write_text("historical entry")
    target = tmp_path / "target"
    sync_contracts(source_skill=source, target_contract=target, profile="runtime")
    assert (target / "SKILL.md").read_text() == "historical entry"


def test_invalid_shared_source_preserves_consumer_snapshot(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "assets").mkdir(parents=True)
    (source / "assets/tool-schemas.json").write_text('{"version":"test"}')
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("consumer state")
    with pytest.raises(FileNotFoundError, match="references"):
        sync_contracts(source_skill=source, target_contract=target, profile="runtime")
    assert (target / "keep.txt").read_text() == "consumer state"


def test_runtime_profile_replaces_snapshot_but_preserves_target_manifest(
    tmp_path: Path,
) -> None:
    target = tmp_path / "runtime" / "home-energy-plant"
    target.mkdir(parents=True)
    manifest = target / "manifest.json"
    manifest.write_text('{"owner":"generator"}\n', encoding="utf-8")
    stale = target / "references" / "runtime" / "removed-v2-file.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale\n", encoding="utf-8")

    result = sync_contracts(
        source_skill=SOURCE_SKILL,
        target_contract=target,
        profile="runtime",
    )

    source_tool_schema = SOURCE_SKILL / "assets" / "tool-schemas.json"
    target_tool_schema = target / "assets" / "tool-schemas.json"
    assert target_tool_schema.read_bytes() == source_tool_schema.read_bytes()
    assert result.contract_version == "9.0.0"
    assert result.sha256["assets/tool-schemas.json"] == sha256(
        source_tool_schema.read_bytes()
    ).hexdigest()
    assert target.joinpath("references/runtime/plant-data-contract.md").is_file()
    assert not target.joinpath("SKILL.md").exists()
    assert not target.joinpath("playbooks").exists()
    assert manifest.read_text(encoding="utf-8") == '{"owner":"generator"}\n'
    assert not stale.exists()


def test_machine_profile_replaces_only_machine_assets(tmp_path: Path) -> None:
    target = tmp_path / "machine" / "home-energy-plant"
    unrelated = target / "consumer-owned.txt"
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text("keep\n", encoding="utf-8")

    result = sync_contracts(
        source_skill=SOURCE_SKILL,
        target_contract=target,
        profile="machine",
    )

    for relative_path in (
        "assets/tool-schemas.json",
        "assets/canonical-plant-schema.json",
    ):
        source = SOURCE_SKILL / relative_path
        synchronized = target / relative_path
        assert synchronized.read_bytes() == source.read_bytes()
        assert result.sha256[relative_path] == sha256(source.read_bytes()).hexdigest()

    assert unrelated.read_text(encoding="utf-8") == "keep\n"
    assert not target.joinpath("playbooks").exists()
