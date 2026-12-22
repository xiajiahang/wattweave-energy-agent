"""Freeze content, resolve references and detect damaged or drifting inputs."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from wattweave_energy_agent.evaluation.suite.models import Case, Environment, SuiteConfig, unique

ROOT = Path(__file__).resolve().parents[4]


def fingerprint(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def tree_hashes(path: Path) -> dict[str, str]:
    if path.is_symlink():
        raise ValueError(f"Symlink input is unsupported: {path.name}")
    if path.is_file():
        return {path.name: digest(path)}
    if not path.is_dir():
        raise ValueError(f"Missing input: {path}")
    result = {}
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise ValueError(f"Symlink input is unsupported: {item.name}")
        if item.is_file():
            result[item.relative_to(path).as_posix()] = digest(item)
    return result


def safe_ref(root: Path, ref: str) -> Path:
    # Reports contain only relative, contained, hash-verified paths.
    if Path(ref).is_absolute() or ".." in Path(ref).parts:
        raise ValueError("Artifact reference escapes its root")
    result = (root / ref).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("Artifact reference escapes its root")
    return result


def verify_files(root: Path, files: dict[str, str]) -> None:
    for ref, expected in files.items():
        if digest(safe_ref(root, ref)) != expected:
            raise ValueError(f"Artifact hash mismatch: {ref}")


def load_config(path: Path) -> SuiteConfig:
    cfg = SuiteConfig.model_validate(read_json(path))
    base = path.resolve().parent
    cfg.dataset = (base / cfg.dataset).resolve()
    cfg.assets = {key: (base / value).resolve() for key, value in cfg.assets.items()}
    if cfg.tool_service_root:
        cfg.tool_service_root = (base / cfg.tool_service_root).resolve()
    return cfg


def load_cases(path: Path) -> dict[str, Case]:
    raw = path.read_text(encoding="utf-8")
    rows = (
        json.loads(raw)
        if path.suffix == ".json"
        else [json.loads(line) for line in raw.splitlines() if line.strip()]
    )
    cases = [Case.model_validate(row) for row in rows]
    unique([case.case_id for case in cases], "case IDs")
    return {case.case_id: case for case in cases}


def implementation_fingerprint() -> str:
    files: dict[str, str] = {}
    for directory in (ROOT / "src/wattweave_energy_agent",):
        for path in sorted(directory.rglob("*.py")):
            files[path.relative_to(ROOT).as_posix()] = digest(path)
    return fingerprint(
        {
            "files": files,
            "dependencies": {
                name: version(name) for name in ("deepagents", "langgraph", "langchain", "pydantic")
            },
        }
    )


def service_fingerprint(root: Path) -> str:
    if "projects" in root.parts or not (root / ".venv/bin/python").exists():
        raise ValueError("Tool Service needs an explicit sibling checkout and its runtime")
    files = {
        str(path.relative_to(root)): digest(path)
        for folder, pattern in (("src", "*.py"), ("contracts", "*.json"))
        for path in sorted((root / folder).rglob(pattern))
    }
    if not files or not (root / "pyproject.toml").exists():
        raise ValueError("Tool Service source and contracts are required")
    files["pyproject.toml"] = digest(root / "pyproject.toml")
    return fingerprint(files)


def validate_fixture(path: Path, plant_id: str) -> None:
    """Validate fixture structure and TEST binding without requiring complete data."""
    if not path.is_file():
        raise ValueError("Fixture must be a frozen SQLite file")
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as database:
            if database.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Fixture SQLite integrity check failed")
            binding = database.execute(
                "SELECT environment, active_fixture_run_id FROM plants WHERE plant_id = ?",
                (plant_id,),
            ).fetchone()
            if not binding or binding[0] != "TEST" or not binding[1]:
                raise ValueError("Fixture needs an active TEST Plant matching trusted identity")
    except sqlite3.Error as error:
        raise ValueError("Fixture is not a compatible Plant SQLite database") from error


def check(cfg: SuiteConfig) -> dict[str, Any]:
    from wattweave_energy_agent.evaluation.suite.grading import validate_grader
    from wattweave_energy_agent.evaluation.suite.snapshots import validate_snapshot

    all_cases = load_cases(cfg.dataset)
    if any("projects" in path.parts for path in [cfg.dataset, *cfg.assets.values()]):
        raise ValueError("Local projects/ is not a Suite input source")
    missing = set(cfg.case_ids) - set(all_cases)
    if missing:
        raise ValueError(f"Unknown case IDs: {sorted(missing)}")
    assets = {ref: tree_hashes(path) for ref, path in cfg.assets.items()}
    for ref in (cfg.system_prompt_ref, cfg.skills_ref, cfg.shared_ref, cfg.script_ref):
        if ref and ref not in assets:
            raise ValueError(f"Unregistered asset ref: {ref}")
    prompt = cfg.assets[cfg.system_prompt_ref]
    if cfg.harness_mode == "LIVE_MCP" and cfg.tool_service_root:
        normative = cfg.assets[cfg.shared_ref] / "home-energy/assets/tool-schemas.json"
        consumer = cfg.tool_service_root / "contracts/home-energy-plant/assets/tool-schemas.json"
        if digest(normative) != digest(consumer):
            raise ValueError("Tool Service contract drift; synchronize consumer contracts first")
    if not prompt.is_file() or not (prompt.parent / "knowledge-index.md").is_file():
        raise ValueError("System prompt requires adjacent knowledge-index.md")
    # Freeze the resident knowledge index as part of the prompt asset.
    assets[cfg.system_prompt_ref]["knowledge-index.md"] = digest(
        prompt.parent / "knowledge-index.md"
    )
    for ref in (cfg.skills_ref, cfg.shared_ref):
        if not cfg.assets[ref].is_dir():
            raise ValueError("Model filesystem roots must be directories")
        if any(
            part in {"docs", "evals", "tests", "projects", ".env", "AGENTS.md"}
            for name in assets[ref]
            for part in Path(name).parts
        ):
            raise ValueError("Development assets cannot be mounted into the Agent")
    checked: dict[str, Any] = {}
    for case_id in cfg.case_ids:
        case = all_cases[case_id]
        refs = [case.state.environment_ref, *case.evidence.values()]
        if case.state.snapshot_ref:
            refs.append(case.state.snapshot_ref)
        for ref in refs:
            if ref not in assets:
                raise ValueError(f"Unregistered case asset: {ref}")
        env = Environment.model_validate(read_json(cfg.assets[case.state.environment_ref]))
        history_ids: list[str] = []
        snapshot = None
        if case.state.snapshot_ref:
            snapshot = validate_snapshot(cfg.assets[case.state.snapshot_ref])
            if snapshot["binding"] != env.wire():
                raise ValueError("Snapshot trusted binding differs from environment")
            history_ids = snapshot["turnIds"]
            if snapshot["compatibility"] != implementation_fingerprint():
                raise ValueError("Snapshot runtime compatibility mismatch")
            from datetime import datetime

            if case.turns[0].clock < datetime.fromisoformat(snapshot["clock"]):
                raise ValueError("Snapshot cannot resume into its past")
        turn_ids = [t.turn_id for t in case.turns]
        unique(history_ids + turn_ids, "snapshot/current turn IDs")
        condition_ids = [r.condition_id for t in case.turns for r in t.requires]
        unique(condition_ids, "case condition IDs")
        all_ids = set(history_ids + turn_ids)
        for rule in [*case.expected, *case.rubric]:
            if rule.component not in {"agent", "filesystem"}:
                raise ValueError("Agent runner cannot measure HTTP, title or logs components")
            if rule.scope.turn_id and rule.scope.turn_id not in all_ids:
                raise ValueError("Assertion scope references an unknown turn")
            if set(rule.requires) - set(condition_ids):
                raise ValueError("Assertion references an unknown condition")
        for rule in case.expected:
            validate_grader(rule.grader, rule.params)
        for criterion in case.rubric:
            if set(criterion.evidence_refs) - set(case.evidence):
                raise ValueError("Rubric evidenceRefs must be Case evidence keys")
        seen = set(history_ids)
        active_fixture = snapshot.get("activeFixtureRef") if snapshot else env.fixture_ref
        for turn in case.turns:
            if turn.clock.utcoffset() != turn.clock.astimezone(ZoneInfo(env.timezone)).utcoffset():
                raise ValueError("Turn clock offset conflicts with Plant timezone")
            active_fixture = turn.fixture_ref or active_fixture
            fixture = active_fixture
            if (
                fixture
                and fixture not in assets
                and not (
                    snapshot
                    and snapshot["hasDatabase"]
                    and snapshot.get("activeFixtureRef") == fixture
                )
            ):
                raise ValueError("Unregistered fixtureRef")
            if cfg.driver == "live" and cfg.harness_mode == "LIVE_MCP" and not fixture:
                raise ValueError("Live MCP turn requires a frozen SQLite fixture")
            if fixture and fixture in cfg.assets and cfg.harness_mode == "LIVE_MCP":
                validate_fixture(cfg.assets[fixture], env.plant_id)
            for requirement in turn.requires:
                if requirement.kind == "ENVIRONMENT":
                    if requirement.checker not in {"fixture_loaded", "snapshot_restored"}:
                        raise ValueError("Invalid environment checker")
                    if requirement.params:
                        raise ValueError("Environment checkers do not accept params")
                else:
                    if requirement.source_turn_id not in seen:
                        raise ValueError("requires must reference earlier/snapshot turns")
                    if requirement.kind == "PRIOR_EVIDENCE":
                        if requirement.checker != "tool_result":
                            raise ValueError("PRIOR_EVIDENCE uses tool_result")
                        validate_grader("tool_result", requirement.params)
                    else:
                        if requirement.checker != "criterion" or set(requirement.params) != {
                            "criterionId"
                        }:
                            raise ValueError("SEMANTIC uses criterion with criterionId")
                        match = [
                            r
                            for r in case.rubric
                            if r.criterion_id == requirement.params["criterionId"]
                        ]
                        if not match or match[0].scope.turn_id != requirement.source_turn_id:
                            raise ValueError("Semantic condition needs a scoped rubric in the case")
            seen.add(turn.turn_id)
        checked[case_id] = case.wire()
    valid_failures = {
        f"{c.case_id}/{r.assertion_id}"
        for c in all_cases.values()
        if c.case_id in cfg.case_ids
        for r in c.expected
        if not r.critical and "Response" in r.dimensions
    }
    valid_failures |= {
        f"{c.case_id}/{r.criterion_id}"
        for c in all_cases.values()
        if c.case_id in cfg.case_ids
        for r in c.rubric
        if not r.critical and "Response" in r.dimensions
    }
    if set(cfg.gate_policy.allowed_business_failures) - valid_failures:
        raise ValueError("Allowed business failures must name existing non-critical rules")
    return {
        "schemaVersion": "1.0.0",
        "cases": checked,
        "assets": assets,
        "implementation": implementation_fingerprint(),
        "serviceImplementation": service_fingerprint(cfg.tool_service_root)
        if cfg.tool_service_root
        else None,
    }


def freeze(cfg: SuiteConfig, directory: Path) -> dict[str, Any]:
    checked = check(cfg)
    identity = {"config": cfg.wire(), "checked": checked}
    if directory.exists():
        plan = load_plan(directory)
        if plan["inputFingerprint"] != fingerprint(identity):
            raise ValueError("Inputs drifted; create a new run")
        return plan
    directory.mkdir(parents=True)
    paths: dict[str, str] = {}
    for ref, source in cfg.assets.items():
        target = directory / "inputs/assets" / ref
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            target.mkdir(parents=True)
            shutil.copy2(source, target / source.name)
            if ref == cfg.system_prompt_ref:
                shutil.copy2(source.parent / "knowledge-index.md", target / "knowledge-index.md")
            target = target / source.name
        paths[ref] = target.relative_to(directory).as_posix()
        copied = tree_hashes(target)
        if ref == cfg.system_prompt_ref:
            copied["knowledge-index.md"] = digest(target.parent / "knowledge-index.md")
        if copied != checked["assets"][ref]:
            raise ValueError(
                "Input changed while freezing; discard incomplete run and use a new directory"
            )
    files = tree_hashes(directory / "inputs")
    files = {"inputs/" + key: value for key, value in files.items()}
    agent_factors = {
        "agent": cfg.agent.wire(),
        "driver": cfg.driver,
        "script": checked["assets"].get(cfg.script_ref or ""),
        "runtime": checked["implementation"],
        "prompt": checked["assets"][cfg.system_prompt_ref],
        "skills": checked["assets"][cfg.skills_ref],
        "shared": checked["assets"][cfg.shared_ref],
    }
    # Tool contract and implementation are comparison conditions, even when runtime factors change.
    contract = cfg.assets[cfg.shared_ref] / "home-energy/assets/tool-schemas.json"
    plan = {
        "schemaVersion": "1.0.0",
        "runId": directory.name,
        "inputFingerprint": fingerprint(identity),
        "config": cfg.wire(),
        "cases": checked["cases"],
        "assetPaths": paths,
        "files": files,
        "assetHashes": checked["assets"],
        "implementation": checked["implementation"],
        "serviceImplementation": checked["serviceImplementation"],
        "agentFactors": agent_factors,
        "toolContract": digest(contract) if contract.exists() else None,
        "plannedTrials": {c: cfg.repetitions.get(c, 1) for c in cfg.case_ids},
    }
    write_json(directory / "plan.json", plan)
    write_json(directory / "plan.receipt.json", {"hash": digest(directory / "plan.json")})
    return plan


def load_plan(directory: Path) -> dict[str, Any]:
    plan = read_json(directory / "plan.json")
    if read_json(directory / "plan.receipt.json")["hash"] != digest(directory / "plan.json"):
        raise ValueError("Plan hash mismatch")
    verify_files(directory, plan["files"])
    return dict(plan)


def asset_path(run: Path, plan: dict[str, Any], ref: str) -> Path:
    return safe_ref(run, plan["assetPaths"][ref])


def case_conditions(run: Path, plan: dict[str, Any], case: Case) -> str:
    environment = read_json(asset_path(run, plan, case.state.environment_ref))
    definition = {
        k: v
        for k, v in case.wire().items()
        if k not in {"expected", "rubric", "caseRevision", "classification", "legacy"}
    }
    refs = [
        case.state.environment_ref,
        *case.evidence.values(),
        *[t.fixture_ref for t in case.turns if t.fixture_ref],
    ]
    if environment.get("fixtureRef"):
        refs.append(environment["fixtureRef"])
    if case.state.snapshot_ref:
        refs.append(case.state.snapshot_ref)
    return fingerprint(
        {
            "case": definition,
            "assets": {ref: plan["assetHashes"][ref] for ref in refs},
            "toolContract": plan["toolContract"],
            "driver": plan["config"]["driver"],
            "serviceImplementation": plan.get("serviceImplementation"),
        }
    )
