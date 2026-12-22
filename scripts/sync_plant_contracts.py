#!/usr/bin/env python3
"""Synchronize canonical Plant contract surfaces into consumer repositories."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

Profile = Literal["runtime", "machine"]
RUNTIME_ENTRIES = ("assets", "references")
LEGACY_RUNTIME_ENTRIES = ("SKILL.md", "agents")
MACHINE_ASSETS = (
    Path("assets/tool-schemas.json"),
    Path("assets/canonical-plant-schema.json"),
)


@dataclass(frozen=True)
class SyncResult:
    contract_version: str
    sha256: Mapping[str, str]


def _file_digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _contract_version(source_skill: Path) -> str:
    schema = json.loads(
        source_skill.joinpath("assets/tool-schemas.json").read_text(encoding="utf-8")
    )
    version = schema.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("tool-schemas.json must define a non-empty string version")
    return version


def _copy_runtime_snapshot(source_skill: Path, target_contract: Path) -> None:
    target_parent = target_contract.parent
    target_parent.mkdir(parents=True, exist_ok=True)
    preserved_manifest = (
        target_contract.joinpath("manifest.json").read_bytes()
        if target_contract.joinpath("manifest.json").is_file()
        else None
    )

    with tempfile.TemporaryDirectory(prefix="plant-contract-", dir=target_parent) as temp_dir:
        staged = Path(temp_dir) / target_contract.name
        staged.mkdir()
        # The shared Plant package no longer has a universal Skill entry.
        # Preserve support for exporting a historical source without requiring
        # that retired entry from the new package.
        entries = (*RUNTIME_ENTRIES, *(name for name in LEGACY_RUNTIME_ENTRIES
                                     if (source_skill / name).exists()))
        for entry_name in entries:
            source = source_skill / entry_name
            destination = staged / entry_name
            if source.is_dir():
                shutil.copytree(source, destination)
            elif source.is_file():
                shutil.copy2(source, destination)
            else:
                raise FileNotFoundError(f"required runtime contract entry is missing: {source}")

        if preserved_manifest is not None:
            staged.joinpath("manifest.json").write_bytes(preserved_manifest)

        backup = Path(temp_dir) / f"{target_contract.name}.previous"
        if target_contract.exists():
            target_contract.replace(backup)
        try:
            staged.replace(target_contract)
        except BaseException:
            if backup.exists() and not target_contract.exists():
                backup.replace(target_contract)
            raise


def _copy_machine_assets(source_skill: Path, target_contract: Path) -> None:
    for relative_path in MACHINE_ASSETS:
        source = source_skill / relative_path
        destination = target_contract / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{destination.name}.",
            delete=False,
        ) as temp_file:
            temporary_path = Path(temp_file.name)
            temp_file.write(source.read_bytes())
        try:
            os.replace(temporary_path, destination)
        finally:
            temporary_path.unlink(missing_ok=True)


def sync_contracts(
    *,
    source_skill: Path,
    target_contract: Path,
    profile: Profile,
) -> SyncResult:
    """Synchronize the shared contract package and return version plus digests."""
    source_skill = source_skill.resolve()
    target_contract = target_contract.resolve()
    version = _contract_version(source_skill)

    if profile == "runtime":
        _copy_runtime_snapshot(source_skill, target_contract)
        synchronized_files = sorted(
            path.relative_to(target_contract)
            for path in target_contract.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        )
    elif profile == "machine":
        _copy_machine_assets(source_skill, target_contract)
        synchronized_files = list(MACHINE_ASSETS)
    else:
        raise ValueError(f"unsupported sync profile: {profile}")

    digests = {
        path.as_posix(): _file_digest(target_contract / path) for path in synchronized_files
    }
    return SyncResult(contract_version=version, sha256=digests)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-package", "--source-skill", dest="source_skill", required=True, type=Path,
        help="Shared Plant package directory (legacy --source-skill remains supported)",
    )
    parser.add_argument("--target-contract", required=True, type=Path)
    parser.add_argument("--profile", required=True, choices=("runtime", "machine"))
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = sync_contracts(
        source_skill=args.source_skill,
        target_contract=args.target_contract,
        profile=args.profile,
    )
    print(
        json.dumps(
            {
                "contractVersion": result.contract_version,
                "sha256": dict(result.sha256),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
