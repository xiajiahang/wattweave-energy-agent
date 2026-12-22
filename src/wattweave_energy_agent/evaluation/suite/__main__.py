"""Explicit local phases; check/report/baseline do not construct model clients."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from wattweave_energy_agent.evaluation.suite.assets import check, load_config, write_json
from wattweave_energy_agent.evaluation.suite.execution import resume_case, run_suite
from wattweave_energy_agent.evaluation.suite.grading import grade_run
from wattweave_energy_agent.evaluation.suite.models import (
    AssertionResult,
    Case,
    Environment,
    Outcome,
    SuiteConfig,
)
from wattweave_energy_agent.evaluation.suite.regression import (
    build_report,
    load_baseline,
    promote_baseline,
    save_report,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="WATTWEAVE Eval Suite")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "run"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        if name == "run":
            command.add_argument("--output", type=Path, required=True)
    resume = commands.add_parser("resume")
    resume.add_argument("--run", type=Path, required=True)
    resume.add_argument("--case-id", required=True)
    resume.add_argument("--trial-id", required=True)
    resume.add_argument("--output", type=Path, required=True)
    grade = commands.add_parser("grade")
    grade.add_argument("--run", type=Path, required=True)
    grade.add_argument("--output", type=Path, required=True)
    grade.add_argument("--with-judge", action="store_true", help="Explicit semantic model phase")
    report = commands.add_parser("report")
    report.add_argument("--run", type=Path, required=True)
    report.add_argument("--grading", type=Path, required=True)
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--baseline", type=Path)
    report.add_argument("--baseline-run", type=Path)
    report.add_argument("--baseline-grading", type=Path)
    report.add_argument("--adjudication", type=Path, action="append", default=[])
    review = commands.add_parser("adjudicate")
    for arg in ("run", "grading", "output"):
        review.add_argument("--" + arg, type=Path, required=True)
    for arg in ("case-id", "trial-id", "assertion-id", "status", "reviewer", "reason"):
        review.add_argument("--" + arg, required=True)
    review.add_argument("--evidence", action="append", required=True)
    baseline = commands.add_parser("baseline")
    baseline.add_argument("--report", type=Path, required=True)
    baseline.add_argument("--output", type=Path, required=True)
    baseline.add_argument("--reviewer", required=True)
    baseline.add_argument("--reason", required=True)
    baseline.add_argument("--previous", type=Path)
    schemas = commands.add_parser("schemas")
    schemas.add_argument("--output", type=Path, required=True)
    adapt = commands.add_parser("adapt")
    adapt.add_argument("--dataset", type=Path, required=True)
    adapt.add_argument("--manifest", type=Path, required=True)
    adapt.add_argument("--case-id", required=True)
    adapt.add_argument("--environment-ref", required=True)
    adapt.add_argument("--evidence", action="append", required=True, help="KEY=ASSET_REF")
    adapt.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    value: Any
    if args.command == "check":
        value = check(load_config(args.config))
        print(json.dumps({"status": "VALID", "cases": list(value["cases"])}, ensure_ascii=False))
    elif args.command == "run":
        value = run_suite(load_config(args.config), args.output.resolve())
        print(json.dumps(value, ensure_ascii=False))
        if any(t.get("observation") != "COMPLETE" for t in value["trials"]):
            return 2
    elif args.command == "resume":
        value = resume_case(
            args.run.resolve(),
            case_id=args.case_id,
            trial_id=args.trial_id,
            output=args.output.resolve(),
        )
        print(json.dumps(value, ensure_ascii=False))
    elif args.command == "grade":
        value = grade_run(args.run.resolve(), args.output.resolve(), with_judge=args.with_judge)
        print(json.dumps({"gradedTrials": len(value["trials"])}))
    elif args.command == "report":
        if args.baseline:
            if args.baseline_run or args.baseline_grading:
                parser.error("Use a baseline reference or direct A/B refs, not both")
            selected = load_baseline(args.baseline)
            args.baseline_run = Path(selected["runRef"])
            args.baseline_grading = Path(selected["gradingRef"])
        value = build_report(
            args.run.resolve(),
            args.grading.resolve(),
            baseline_run=args.baseline_run,
            baseline_grading=args.baseline_grading,
        )
        if args.adjudication:
            from wattweave_energy_agent.evaluation.suite.adjudication import load_adjudication

            reviews = [load_adjudication(path) for path in args.adjudication]
            if any(
                r["gradingHash"] != value["gradingHash"] or r["runRef"] != value["runRef"]
                for r in reviews
            ):
                raise ValueError("Review belongs to a different run or grading")
            value["manualResults"] = reviews
        save_report(value, args.output.resolve())
        print(json.dumps({"status": value["status"], "report": str(args.output.resolve())}))
        return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}[value["status"]]
    elif args.command == "adjudicate":
        from wattweave_energy_agent.evaluation.suite.adjudication import save_adjudication

        save_adjudication(
            run=args.run.resolve(),
            grading=args.grading.resolve(),
            output=args.output.resolve(),
            case_id=args.case_id,
            trial_id=args.trial_id,
            assertion_id=args.assertion_id,
            status=args.status,
            reviewer=args.reviewer,
            reason=args.reason,
            evidence_refs=args.evidence,
        )
    elif args.command == "baseline":
        promote_baseline(
            args.report.resolve(),
            args.output.resolve(),
            reviewer=args.reviewer,
            reason=args.reason,
            previous=args.previous,
        )
        print(json.dumps({"baseline": str(args.output.resolve())}))
    elif args.command == "adapt":
        from wattweave_energy_agent.evaluation.suite.legacy import adapt_case

        rows = [json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()]
        manifest = [
            json.loads(line) for line in args.manifest.read_text().splitlines() if line.strip()
        ]
        old = next(r for r in rows if r["caseId"] == args.case_id)
        row = next(r for r in manifest if r["caseId"] == args.case_id)
        case = adapt_case(
            old,
            row,
            environment_ref=args.environment_ref,
            evidence=dict(v.split("=", 1) for v in args.evidence),
        )
        write_json(args.output, [case.wire()])
    elif args.command == "schemas":
        from wattweave_energy_agent.evaluation.suite.grading import GRADERS

        args.output.mkdir(parents=True, exist_ok=False)
        for name, model in (
            ("case", Case),
            ("config", SuiteConfig),
            ("environment", Environment),
            ("outcome", Outcome),
            ("assertion-result", AssertionResult),
        ):
            write_json(args.output / f"{name}.schema.json", model.model_json_schema(by_alias=True))
        write_json(
            args.output / "graders.schema.json",
            {
                "schemaVersion": "1.0.0",
                "graders": {name: model.model_json_schema() for name, model in GRADERS.items()},
            },
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
