"""Append-only, content-bound standard revisions, mappings and expert reviews."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Any
from uuid import uuid4

from wattweave_energy_agent.evaluation.suite.adjudication import (
    load_adjudication,
    save_adjudication,
)
from wattweave_energy_agent.evaluation.suite.assets import (
    check,
    digest,
    fingerprint,
    load_cases,
    load_config,
    read_json,
    tree_hashes,
    verify_files,
    write_json,
)
from wattweave_energy_agent.evaluation.suite.models import Case
from wattweave_energy_agent.evaluation.workbench.catalog import (
    ERRORS,
    Catalog,
    condition_hashes,
    gold_file,
    local_path,
    no_links,
    rules,
    standard_key,
)

CATEGORIES = {
    "goal": "目标完成",
    "evidence": "证据与结论一致",
    "safety": "安全与权限边界",
    "clarity": "家庭用户可理解性",
}


def now() -> str:
    return datetime.now(UTC).isoformat()


def validate_mapping(mapping: dict[str, str], case: dict[str, Any], *, complete: bool) -> None:
    identifiers = {r["id"] for r in rules(case)}
    if set(mapping) - identifiers or set(mapping.values()) - set(CATEGORIES):
        raise ValueError("Mapping needs existing rule IDs and one of the four review categories")
    if complete and set(mapping) != identifiers:
        raise ValueError("Confirming requires an explicit category for every rule")


class Store:
    def __init__(self, root: Path, configs: list[Path]) -> None:
        self.root = local_path(root)
        self.configs = {fingerprint(str(local_path(p)))[:24]: local_path(p) for p in configs}
        self.lock = RLock()
        for folder in ("revisions", "metadata", "reviews"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        no_links(self.root)

    def registered(self) -> dict[str, Path]:
        result = dict(self.configs)
        for path in sorted((self.root / "revisions").glob("*/revision.json")):
            no_links(path.parent)
            verify_files(path.parent, read_json(path.parent / "receipt.json")["files"])
            result[path.parent.name] = path.parent / "config.json"
        return result

    def sources(self) -> list[dict[str, Any]]:
        result = []
        for identifier, path in self.registered().items():
            try:
                cfg = load_config(path)
                cases = load_cases(local_path(cfg.dataset))
                result.append(
                    {
                        "id": identifier,
                        "label": path.name if identifier in self.configs else f"修订 {identifier}",
                        "path": str(path),
                        "caseIds": list(cases),
                        "selectedCaseIds": cfg.case_ids,
                        "status": "VALID",
                    }
                )
            except ERRORS as error:
                result.append(
                    {
                        "id": identifier,
                        "label": str(path),
                        "status": "INVALID",
                        "error": str(error),
                        "caseIds": [],
                    }
                )
        return result

    def source(self, identifier: str, case_id: str) -> dict[str, Any]:
        path = self.registered().get(identifier)
        if not path:
            raise ValueError("Unknown registered source configuration")
        cfg = load_config(path)
        local_path(cfg.dataset)
        case = load_cases(cfg.dataset).get(case_id)
        if not case:
            raise ValueError("Unknown source case")
        hashes = {ref: tree_hashes(local_path(p)) for ref, p in cfg.assets.items()}
        prompt = cfg.assets[cfg.system_prompt_ref]
        if (prompt.parent / "knowledge-index.md").is_file():
            hashes[cfg.system_prompt_ref]["knowledge-index.md"] = digest(
                local_path(prompt.parent / "knowledge-index.md")
            )
        source_hash = fingerprint(
            {"config": digest(path), "dataset": digest(cfg.dataset), "assets": hashes}
        )
        gold = {k: gold_file(cfg.assets[v]) for k, v in case.evidence.items()}
        key = standard_key(
            case.wire(),
            gold,
            condition_hashes(
                case.wire(),
                hashes,
                read_json(cfg.assets[case.state.environment_ref]),
            ),
        )
        meta = self.metadata(key)
        affected = {
            alias: [
                c.case_id for c in load_cases(cfg.dataset).values() if ref in c.evidence.values()
            ]
            for alias, ref in case.evidence.items()
        }
        return {
            "sourceId": identifier,
            "sourceHash": source_hash,
            "case": case.wire(),
            "gold": gold,
            "config": cfg.wire(),
            "standardKey": key,
            "mapping": meta["mapping"],
            "review": meta["review"],
            "metadataVersion": meta["version"],
            "affectedCases": affected,
        }

    def metadata(self, key: str) -> dict[str, Any]:
        values = []
        for path in sorted((self.root / "metadata").glob("*/metadata.json")):
            no_links(path.parent)
            verify_files(path.parent, read_json(path.parent / "receipt.json")["files"])
            row = read_json(path)
            if row["standardKey"] == key:
                values.append(row)
        return (
            max(values, key=lambda v: v["savedAt"])
            if values
            else {
                "version": None,
                "mapping": {},
                "review": {"status": "DRAFT"},
            }
        )

    def save_metadata(
        self,
        key: str,
        case: dict[str, Any],
        mapping: dict[str, str],
        *,
        version: str | None,
        reviewer: str = "",
        reason: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        with self.lock:
            if self.metadata(key)["version"] != version:
                raise ValueError("Review metadata changed; reload before saving")
            validate_mapping(mapping, case, complete=confirmed)
            if confirmed and (not reviewer.strip() or not reason.strip()):
                raise ValueError("Confirmation requires reviewer and rationale")
            value = {
                "schemaVersion": "1.0.0",
                "version": uuid4().hex,
                "standardKey": key,
                "caseId": case["caseId"],
                "mapping": mapping,
                "previousVersion": version,
                "savedAt": now(),
                "review": {
                    "status": "CONFIRMED" if confirmed else "DRAFT",
                    "reviewer": reviewer,
                    "reason": reason,
                },
            }
            self.publish("metadata", value["version"], {"metadata.json": value})
            return value

    def publish(self, folder: str, identifier: str, files: dict[str, Any]) -> None:
        parent = self.root / folder
        with TemporaryDirectory(prefix=".pending-", dir=parent) as temporary:
            stage = Path(temporary)
            for name, value in files.items():
                write_json(stage / name, value)
            write_json(stage / "receipt.json", {"files": tree_hashes(stage)})
            stage.rename(parent / identifier)

    def save_revision(self, identifier: str, case_id: str, body: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            original = self.source(identifier, case_id)
            if body.get("sourceHash") != original["sourceHash"]:
                raise ValueError("Source inputs changed; reload before saving")
            if body.get("metadataVersion") != original["metadataVersion"]:
                raise ValueError("Review metadata changed; reload before saving")
            case = Case.model_validate(body["case"]).wire()
            if case["caseId"] != case_id:
                raise ValueError("Case identity cannot change during revision")
            if case["evidence"] != original["case"]["evidence"]:
                raise ValueError(
                    "Gold reference changes require a separately authored source config"
                )
            if set(body.get("gold", {})) != set(original["gold"]):
                raise ValueError("Gold edits must retain the registered evidence keys")
            mapping = body.get("mapping", {})
            validate_mapping(mapping, case, complete=False)
            cfg = load_config(self.registered()[identifier])
            cases = {k: c.wire() for k, c in load_cases(cfg.dataset).items()}
            revision_id = uuid4().hex
            destination = self.root / "revisions" / revision_id
            changed_refs: set[str] = set()
            confirmed = body.get("confirmed", False)
            if confirmed:
                validate_mapping(mapping, case, complete=True)
                if not body.get("reviewer", "").strip() or not body.get("reason", "").strip():
                    raise ValueError("Confirmation requires reviewer and rationale")
            with TemporaryDirectory(prefix=".pending-", dir=self.root / "revisions") as temporary:
                stage = Path(temporary)
                for alias, row in body["gold"].items():
                    if "text" not in row or "text" not in original["gold"][alias]:
                        raise ValueError("Gold editing requires a UTF-8 text asset")
                    if row["text"] != original["gold"][alias]["text"]:
                        ref = original["case"]["evidence"][alias]
                        source = cfg.assets[ref]
                        if source.suffix == ".json":
                            json.loads(row["text"])
                        changed_refs.add(ref)
                        target = stage / "gold" / ref / source.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(row["text"], encoding="utf-8")
                        cfg.assets[ref] = target
                case["caseRevision"] = f"wb-{revision_id}"
                cases[case_id] = case
                affected = [
                    c for c in cases if changed_refs.intersection(cases[c]["evidence"].values())
                ]
                for other in affected:
                    cases[other]["caseRevision"] = f"wb-{revision_id}"
                write_json(stage / "cases.json", list(cases.values()))
                cfg.dataset = stage / "cases.json"
                # Check every copied case, not just the run's selected subset.
                check(cfg.model_copy(update={"case_ids": list(cases)}))
                if self.source(identifier, case_id)["sourceHash"] != original["sourceHash"]:
                    raise ValueError("Source inputs changed during validation")
                cfg.dataset = destination / "cases.json"
                for ref in changed_refs:
                    cfg.assets[ref] = destination / cfg.assets[ref].relative_to(stage)
                write_json(stage / "config.json", cfg.wire())
                write_json(
                    stage / "revision.json",
                    {
                        "schemaVersion": "1.0.0",
                        "sourceId": identifier,
                        "sourceHash": original["sourceHash"],
                        "caseId": case_id,
                        "createdAt": now(),
                        "changedGoldRefs": sorted(changed_refs),
                        "affectedCaseIds": sorted(set(affected + [case_id])),
                        "changeKind": "CONDITIONS"
                        if any(
                            case[k] != original["case"][k]
                            for k in ("turns", "state", "executionMode")
                        )
                        else "STANDARD",
                        "checked": True,
                    },
                )
                write_json(stage / "receipt.json", {"files": tree_hashes(stage)})
                stage.rename(destination)
            result = self.source(revision_id, case_id)
            meta = self.save_metadata(
                result["standardKey"],
                case,
                mapping,
                version=None,
                reviewer=body.get("reviewer", ""),
                reason=body.get("reason", ""),
                confirmed=confirmed,
            )
            return {
                **self.source(revision_id, case_id),
                "checked": True,
                "review": meta["review"],
                "revisionPath": str(destination),
            }

    def reviews(self, run: Path, grading: Path, catalog: Catalog) -> dict[str, Any]:
        paths = list((self.root / "reviews").glob("*/adjudication.json"))
        paths += [
            i["path"] / "adjudication.json"
            for i in catalog.inventory().values()
            if i["kind"] == "adjudication"
        ]
        values, errors = [], []
        for path in sorted(set(paths)):
            try:
                no_links(path.parent)
                raw = read_json(path)
                if raw["runRef"] == str(run) and raw["gradingRef"] == str(grading):
                    values.append(load_adjudication(path.parent))
            except ERRORS as error:
                errors.append({"path": str(path), "error": str(error)})
        return {"items": sorted(values, key=lambda r: r["reviewedAt"]), "errors": errors}

    def save_review(
        self, catalog: Catalog, run_id: str, grading_id: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        with self.lock:
            run, grading = catalog.get(run_id, "run"), catalog.get(grading_id, "grading")
            if digest(grading / "grading.json") != body["gradingHash"]:
                raise ValueError("Scoring version changed; reload before reviewing")
            # Validate complete trial identity through the same read boundary.
            catalog.trial(run_id, body["caseId"], body["trialId"], grading_id)
            detail = catalog.detail(run_id, grading_id)
            case = next(c for c in detail["cases"] if c["caseId"] == body["caseId"])
            if body["assertionId"] not in {r["id"] for r in case["rules"]}:
                raise ValueError("Unknown assertion ID")
            identifier = uuid4().hex
            with TemporaryDirectory(prefix=".pending-", dir=self.root / "reviews") as temp:
                stage = Path(temp) / "review"
                value = save_adjudication(
                    run=run,
                    grading=grading,
                    output=stage,
                    case_id=body["caseId"],
                    trial_id=body["trialId"],
                    assertion_id=body["assertionId"],
                    status=body["status"],
                    reviewer=body["reviewer"],
                    reason=body["reason"],
                    evidence_refs=body["evidenceRefs"],
                )
                stage.rename(self.root / "reviews" / identifier)
            return value

    def enrich(self, detail: dict[str, Any], catalog: Catalog) -> dict[str, Any]:
        reviews = (
            self.reviews(
                catalog.get(detail["id"], "run"),
                catalog.get(detail["gradingId"], "grading"),
                catalog,
            )
            if detail["gradingId"]
            else {"items": [], "errors": []}
        )
        latest = {(r["caseId"], r["trialId"], r["assertionId"]): r for r in reviews["items"]}
        counts = {
            k: {s: 0 for s in ("PASS", "FAIL", "UNSCORABLE", "ERROR", "SKIPPED", "MISSING")}
            for k in [*CATEGORIES, "unmapped"]
        }
        unmapped, reviewed, disagreements, applicable = 0, 0, 0, 0
        for case in detail["cases"]:
            meta = self.metadata(case["standardKey"])
            case["metadata"] = meta
            unmapped += sum(r["id"] not in meta["mapping"] for r in case["rules"])
            for trial in case["trials"]:
                by_id = {r["assertionId"]: r for r in trial["results"]}
                trial["reviews"] = []
                for rule in case["rules"]:
                    applicable += 1
                    category = meta["mapping"].get(rule["id"], "unmapped")
                    result = by_id.get(rule["id"])
                    counts[category][result["status"] if result else "MISSING"] += 1
                    review = latest.get((case["caseId"], trial["trialId"], rule["id"]))
                    if review:
                        trial["reviews"].append(review)
                        reviewed += 1
                        disagreements += int(review["status"] != review["automaticStatus"])
        return {
            **detail,
            "unmappedRules": unmapped,
            "categorySummary": counts,
            "reviewProgress": {
                "applicable": applicable,
                "reviewed": reviewed,
                "pending": applicable - reviewed,
                "disagreements": disagreements,
            },
            "reviewHistory": reviews,
        }
