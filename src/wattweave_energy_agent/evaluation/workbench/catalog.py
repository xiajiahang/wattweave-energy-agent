"""Read verified Suite facts through registered local artifact roots."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from wattweave_energy_agent.evaluation.suite.assets import (
    asset_path,
    digest,
    fingerprint,
    load_plan,
    read_json,
    safe_ref,
    verify_files,
)
from wattweave_energy_agent.evaluation.suite.grading import View, load_outcome
from wattweave_energy_agent.evaluation.suite.models import Case, Environment
from wattweave_energy_agent.evaluation.suite.regression import load_grading

ERRORS = (ValueError, OSError, KeyError, TypeError)
KINDS = {
    "plan.json": "run",
    "grading.json": "grading",
    "report.json": "report",
    "adjudication.json": "adjudication",
}
PRUNE = {"projects", ".git", "node_modules", "__pycache__", "inputs", "trials"}


def local_path(path: Path) -> Path:
    if "projects" in path.parts or "projects" in path.resolve().parts:
        raise ValueError("projects/ is not a Workbench input")
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Symlink input is unsupported")
    return path.resolve()


def no_links(root: Path) -> None:
    local_path(root)
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in [*folders, *files]:
            if (Path(directory) / name).is_symlink():
                raise ValueError("Symlink artifact is unsupported")


def rules(case: dict[str, Any]) -> list[dict[str, Any]]:
    value = Case.model_validate(case).wire()
    return [
        {**row, "id": row.get("assertionId", row.get("criterionId")), "kind": kind}
        for kind, rows in (("CODE", value["expected"]), ("RUBRIC", value["rubric"]))
        for row in rows
    ]


def condition_hashes(
    case: dict[str, Any], assets: dict[str, Any], environment: dict[str, Any]
) -> dict[str, Any]:
    env = Environment.model_validate(environment)
    refs = {
        case["state"]["environmentRef"],
        case["state"].get("snapshotRef"),
        env.fixture_ref,
        *(t.get("fixtureRef") for t in case["turns"]),
    }
    return {ref: assets[ref] for ref in sorted(r for r in refs if r and r in assets)}


def standard_key(case: dict[str, Any], gold: dict[str, Any], conditions: dict[str, Any]) -> str:
    return fingerprint(
        {
            "case": Case.model_validate(case).wire(),
            "gold": {k: v["hash"] for k, v in gold.items()},
            "conditions": conditions,
        }
    )


def gold_file(path: Path) -> dict[str, Any]:
    local_path(path)
    if not path.is_file():
        return {"error": "Gold must be a text file", "hash": None, "path": str(path)}
    try:
        return {
            "text": path.read_text(encoding="utf-8"),
            "hash": digest(path),
            "format": "json" if path.suffix == ".json" else "text",
            "path": str(path),
        }
    except UnicodeError:
        return {"error": "Gold is not UTF-8 text", "hash": digest(path), "path": str(path)}


class Catalog:
    def __init__(self, root: Path) -> None:
        self.root = local_path(root)

    def inventory(self) -> dict[str, dict[str, Any]]:
        found = {}
        for directory, folders, files in os.walk(self.root, followlinks=False):
            parent = Path(directory)
            folders[:] = sorted(
                f for f in folders if f not in PRUNE and not (parent / f).is_symlink()
            )
            for name, kind in KINDS.items():
                if name in files:
                    identifier = fingerprint(str(parent / name))[:24]
                    found[identifier] = {
                        "id": identifier,
                        "kind": kind,
                        "path": parent,
                        "label": parent.relative_to(self.root).as_posix(),
                    }
        return found

    def get(self, identifier: str, kind: str) -> Path:
        item = self.inventory().get(identifier)
        if not item or item["kind"] != kind:
            raise ValueError("Unknown registered artifact ID")
        path: Path = item["path"]
        no_links(path)
        return path

    def related(self, run: Path, kind: str) -> list[dict[str, Any]]:
        items = []
        for item in self.inventory().values():
            if item["kind"] != kind:
                continue
            row = {k: v for k, v in item.items() if k != "path"}
            raw = None
            try:
                path = item["path"]
                no_links(path)
                raw = read_json(path / f"{kind}.json")
                if Path(raw["runRef"]).resolve() != run:
                    continue
                if kind == "grading":
                    value = load_grading(run, path)
                else:
                    verify_files(path, read_json(path / "report.receipt.json")["files"])
                    if raw["planHash"] != digest(run / "plan.json"):
                        raise ValueError("Report belongs to a different frozen plan")
                    # Report links must resolve to registered artifacts, never arbitrary disk paths.
                    allowed = {
                        i["path"] for i in self.inventory().values() if i["kind"] == "grading"
                    }
                    if Path(raw["gradingRef"]).resolve() not in allowed:
                        raise ValueError("Report grading is not registered")
                    load_grading(run, Path(raw["gradingRef"]))
                    if raw["gradingHash"] != digest(Path(raw["gradingRef"]) / "grading.json"):
                        raise ValueError("Report scoring version mismatch")
                    value = raw
                items.append({**row, "status": "VALID", "value": value})
            except ERRORS as error:
                # An unreadable header cannot be associated reliably with one run.
                if isinstance(raw, dict) and raw.get("runRef") == str(run):
                    items.append({**row, "status": "INVALID", "error": str(error)})
        return items

    def runs(self) -> list[dict[str, Any]]:
        items = []
        for item in self.inventory().values():
            if item["kind"] != "run":
                continue
            row = {k: v for k, v in item.items() if k != "path"}
            try:
                no_links(item["path"])
                plan = load_plan(item["path"])
                items.append(
                    {
                        **row,
                        "status": "VALID",
                        "caseCount": len(plan["cases"]),
                        "driver": plan["config"]["driver"],
                        "runId": plan["runId"],
                    }
                )
            except ERRORS as error:
                items.append({**row, "status": "INVALID", "error": str(error)})
        return items

    def trace_links(self, run: Path) -> dict[str, dict[str, Any]]:
        links = {}
        for parent in (run.parent, run):
            if not parent.is_relative_to(self.root):
                continue
            path = parent / "langsmith-verification.json"
            if not path.exists():
                continue
            local_path(path)
            value = read_json(path)
            if not isinstance(value, dict) or not isinstance(value.get("rows"), list):
                raise ValueError("Invalid local LangSmith verification record")
            for row in value["rows"]:
                if not isinstance(row, dict) or not isinstance(row.get("trace"), dict):
                    continue
                identifier, url = row["trace"].get("runId"), row.get("url")
                if not isinstance(identifier, str) or not isinstance(url, str):
                    continue
                parsed = urlsplit(url)
                if (
                    parsed.scheme != "https"
                    or parsed.hostname != "smith.langchain.com"
                    or parsed.username
                    or parsed.password
                    or parsed.port not in {None, 443}
                    or not parsed.path.endswith(f"/r/{identifier}")
                    or not all(isinstance(row.get(k), str) for k in ("caseId", "trialId", "turnId"))
                ):
                    continue
                links[identifier] = {
                    "url": url,
                    "caseId": row["caseId"],
                    "trialId": row["trialId"],
                    "turnId": row["turnId"],
                    "recordedRootVerified": row.get("remoteRootVerified") is True,
                    "sourceRef": path.relative_to(self.root).as_posix(),
                    "sourceHash": digest(path),
                }
        return links

    def detail(self, identifier: str, grading_id: str | None = None) -> dict[str, Any]:
        run = self.get(identifier, "run")
        plan = load_plan(run)
        grades = self.related(run, "grading")
        chosen = (
            next((g for g in grades if g["id"] == grading_id), None)
            if grading_id
            else next((g for g in reversed(grades) if g["status"] == "VALID"), None)
        )
        if grading_id and (not chosen or chosen["status"] != "VALID"):
            raise ValueError("Selected scoring version is invalid or belongs to another run")
        scored = (
            {(t["caseId"], t["trialId"]): t for t in chosen["value"]["trials"]} if chosen else {}
        )
        cases = []
        actual = 0
        trace_links, trace_error = {}, None
        try:
            trace_links = self.trace_links(run)
        except ERRORS as error:
            trace_error = str(error)
        for case_id, raw in plan["cases"].items():
            case = Case.model_validate(raw).wire()
            gold = {k: gold_file(asset_path(run, plan, v)) for k, v in case["evidence"].items()}
            trials = []
            for index in range(1, plan["plannedTrials"][case_id] + 1):
                trial_id = f"trial-{index:03d}"
                root = run / "trials" / case_id / trial_id
                row: dict[str, Any] = {
                    "trialId": trial_id,
                    "status": "MISSING",
                    "turns": [],
                    "results": scored.get((case_id, trial_id), {}).get("results", []),
                }
                if (root / "outcome.json").exists():
                    actual += 1
                    try:
                        outcome = load_outcome(root)
                        if (outcome.run_id, outcome.case_id, outcome.trial_id) != (
                            plan["runId"],
                            case_id,
                            trial_id,
                        ):
                            raise ValueError("Outcome identity differs from frozen trial")
                        view = View(root, outcome)
                        row.update(
                            status=outcome.observation,
                            turns=[
                                {k: v for k, v in t.items() if k not in {"state", "events"}}
                                for t in view.turns.values()
                            ],
                            currentTurnIds=[t.turn_id for t in outcome.turns],
                            observation=outcome.wire()["turns"],
                        )
                    except ERRORS as error:
                        row.update(status="INVALID", error=str(error), results=[])
                trials.append(row)
            cases.append(
                {
                    "caseId": case_id,
                    "case": case,
                    "gold": gold,
                    "rules": rules(case),
                    "standardKey": standard_key(
                        case,
                        gold,
                        condition_hashes(
                            case,
                            plan["assetHashes"],
                            read_json(asset_path(run, plan, case["state"]["environmentRef"])),
                        ),
                    ),
                    "trials": trials,
                }
            )
        return {
            "id": identifier,
            "runId": plan["runId"],
            "path": str(run),
            "plan": plan,
            "cases": cases,
            "gradings": [{k: v for k, v in g.items() if k != "value"} for g in grades],
            "gradingId": chosen["id"] if chosen else None,
            "gradingHash": digest(self.get(chosen["id"], "grading") / "grading.json")
            if chosen
            else None,
            "reports": self.related(run, "report"),
            "plannedTrials": sum(plan["plannedTrials"].values()),
            "actualTrials": actual,
            "unmappedRules": sum(len(c["rules"]) for c in cases),
            "traceLinks": trace_links,
            "traceAuditError": trace_error,
        }

    def trial(
        self, identifier: str, case_id: str, trial_id: str, grading_id: str | None = None
    ) -> dict[str, Any]:
        run = self.get(identifier, "run")
        plan = load_plan(run)
        if case_id not in plan["cases"] or trial_id not in {
            f"trial-{i:03d}" for i in range(1, plan["plannedTrials"][case_id] + 1)
        }:
            raise ValueError("Unknown planned trial")
        root = run / "trials" / case_id / trial_id
        outcome = load_outcome(root)
        view = View(root, outcome)
        judge_files = []
        if grading_id:
            directory = self.get(grading_id, "grading")
            grade = load_grading(run, directory)
            judge_files = [f for f in grade["files"] if f.startswith(f"{case_id}/{trial_id}/")]
        return {
            "events": view.events,
            "turns": list(view.turns.values()),
            "historyRef": outcome.history_ref,
            "files": sorted(outcome.files),
            "judgeFiles": judge_files,
        }

    def artifact(
        self, identifier: str, ref: str, *, case_id: str | None = None, trial_id: str | None = None
    ) -> dict[str, str]:
        entry = self.inventory().get(identifier)
        if not entry:
            raise ValueError("Unknown registered artifact ID")
        directory = self.get(identifier, entry["kind"])
        if entry["kind"] == "run" and case_id and trial_id:
            self.trial(identifier, case_id, trial_id)
            directory = directory / "trials" / case_id / trial_id
            allowed = load_outcome(directory).files
        elif entry["kind"] == "run":
            allowed = {
                "plan.json": digest(directory / "plan.json"),
                **load_plan(directory)["files"],
            }
        elif entry["kind"] == "grading":
            value = read_json(directory / "grading.json")
            runs = {i["path"] for i in self.inventory().values() if i["kind"] == "run"}
            if Path(value["runRef"]).resolve() not in runs:
                raise ValueError("Grading run is not registered")
            allowed = {
                "grading.json": digest(directory / "grading.json"),
                **load_grading(Path(value["runRef"]), directory)["files"],
            }
        else:
            allowed = read_json(directory / "report.receipt.json")["files"]
            verify_files(directory, allowed)
        if ref not in allowed:
            raise ValueError("Artifact is not in the sealed manifest")
        path = local_path(safe_ref(directory, ref))
        if digest(path) != allowed[ref]:
            raise ValueError("Artifact hash mismatch")
        if path.stat().st_size > 4_000_000:
            return {"ref": ref, "text": "Large artifact exceeds the 4 MB preview limit."}
        try:
            return {"ref": ref, "text": path.read_text(encoding="utf-8")}
        except UnicodeError:
            return {"ref": ref, "text": "Binary snapshot; preview its JSON manifest instead."}
