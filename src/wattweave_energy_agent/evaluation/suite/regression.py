"""Pure offline comparison, independent gates and reviewed immutable baselines."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from wattweave_energy_agent.evaluation.suite.assets import (
    digest,
    fingerprint,
    load_plan,
    read_json,
    tree_hashes,
    verify_files,
    write_json,
)
from wattweave_energy_agent.evaluation.suite.grading import load_outcome
from wattweave_energy_agent.evaluation.suite.models import AssertionResult, Case, Rule, SuiteConfig


def load_grading(run: Path, directory: Path) -> dict[str, Any]:
    grading = read_json(directory / "grading.json")
    if read_json(directory / "grading.receipt.json")["hash"] != digest(directory / "grading.json"):
        raise ValueError("Grading hash mismatch")
    verify_files(directory, grading["files"])
    if grading["planHash"] != digest(run / "plan.json") or Path(grading["runRef"]) != run.resolve():
        raise ValueError("Grading belongs to a different run")
    plan = load_plan(run)
    seen_trials: set[tuple[str, str]] = set()
    for trial in grading["trials"]:
        key = (trial["caseId"], trial["trialId"])
        if key in seen_trials or key[0] not in plan["cases"]:
            raise ValueError("Duplicate or unknown grading trial")
        seen_trials.add(key)
        if key[1] not in {f"trial-{i:03d}" for i in range(1, plan["plannedTrials"][key[0]] + 1)}:
            raise ValueError("Grading trial outside the frozen repeat plan")
        case = Case.model_validate(plan["cases"][key[0]])
        rules: dict[str, Rule] = {r.assertion_id: r for r in case.expected}
        rules.update({r.criterion_id: r for r in case.rubric})
        results = [AssertionResult.model_validate(r) for r in trial["results"]]
        if len(results) != len(rules) or {r.assertion_id for r in results} != set(rules):
            raise ValueError("Grading assertion IDs differ from the frozen case")
        for result in results:
            rule = rules[result.assertion_id]
            if result.rule_fingerprint != fingerprint(rule.wire()) or (
                result.required != rule.required
                or result.critical != rule.critical
                or result.dimensions != rule.dimensions
                or result.scope != rule.scope
                or result.component != rule.component
                or result.safety_dimension != rule.safety_dimension
                or result.kind
                != (
                    "CODE"
                    if result.assertion_id in {r.assertion_id for r in case.expected}
                    else "RUBRIC"
                )
            ):
                raise ValueError("Grading rule metadata differs from frozen requirements")
        trial_root = run / trial["outcomeRef"]
        if digest(trial_root / "outcome.json") != trial["outcomeHash"]:
            raise ValueError("Grading Outcome hash mismatch")
        load_outcome(trial_root)
    return {**grading, "_directory": str(directory.resolve())}


def rows(grading: dict[str, Any]) -> dict[tuple[str, str, str | None], list[dict[str, Any]]]:
    result: dict[tuple[str, str, str | None], list[dict[str, Any]]] = {}
    for trial in grading["trials"]:
        for assertion in trial["results"]:
            key = (trial["caseId"], assertion["assertionId"], assertion["scope"]["turnId"])
            result.setdefault(key, []).append(
                {
                    **assertion,
                    "trialId": trial["trialId"],
                    "conditionsFingerprint": trial["conditionsFingerprint"],
                    "outcomeRef": trial["outcomeRef"],
                }
            )
    return result


def distribution(values: list[dict[str, Any]], planned: int) -> dict[str, Any]:
    counts = Counter(v["status"] for v in values)
    valid = counts["PASS"] + counts["FAIL"]
    return {
        "planned": planned,
        "actual": len(values),
        "valid": valid,
        "pass": counts["PASS"],
        "fail": counts["FAIL"],
        "unscored": len(values) - valid,
        "missing": max(0, planned - len(values)),
        "counts": dict(counts),
        "reasons": [
            {
                "trialId": v["trialId"],
                "status": v["status"],
                "reason": v["reason"],
                "evidenceRefs": v["evidenceRefs"],
                "outcomeRef": v["outcomeRef"],
            }
            for v in values
        ],
    }


def scorer_identity(value: dict[str, Any]) -> Any:
    return {
        key: value["scorer"].get(key)
        for key in ("name", "version", "configFingerprint", "implementationFingerprint")
    }


def compare(
    current_plan: dict[str, Any],
    current: dict[str, Any],
    baseline_plan: dict[str, Any] | None,
    baseline: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    now, before = rows(current), rows(baseline) if baseline else {}
    diffs = []
    for key in sorted(set(now) | set(before), key=str):
        case_id, assertion_id, scope = key
        current_rows, old_rows = now.get(key, []), before.get(key, [])
        planned = current_plan["plannedTrials"].get(case_id, 0)
        old_planned = baseline_plan["plannedTrials"].get(case_id, 0) if baseline_plan else 0
        n, b = distribution(current_rows, planned), distribution(old_rows, old_planned)
        reason = None
        if not baseline:
            category = "CURRENT_FAILURE" if n["fail"] else "CURRENT_RESULT"
        elif not old_rows:
            category = "ADDED"
        elif not current_rows:
            category = "REMOVED_OR_MISSING"
        elif planned != old_planned:
            category, reason = "INCOMPARABLE", "REPETITION_PLAN_CHANGED"
        elif {v["conditionsFingerprint"] for v in current_rows} != {
            v["conditionsFingerprint"] for v in old_rows
        }:
            category, reason = "INCOMPARABLE", "EXPERIMENT_CONDITIONS_CHANGED"
        elif {v["ruleFingerprint"] for v in current_rows} != {
            v["ruleFingerprint"] for v in old_rows
        }:
            category, reason = "INCOMPARABLE", "ASSERTION_CHANGED"
        elif {fingerprint(scorer_identity(v)) for v in current_rows} != {
            fingerprint(scorer_identity(v)) for v in old_rows
        }:
            category, reason = "INCOMPARABLE", "SCORER_CHANGED"
        elif n["unscored"] + n["missing"] > b["unscored"] + b["missing"]:
            category = "SCOREABILITY_DEGRADED"
        elif n["fail"] and not b["valid"]:
            category = "CURRENT_FAILURE_BASELINE_UNSCORED"
        elif n["fail"] > b["fail"]:
            category = "REGRESSED"
        elif n["fail"] < b["fail"]:
            category = "RECOVERED"
        elif n["fail"]:
            category = "PERSISTENT_FAILURE"
        else:
            category = "UNCHANGED"
        owner = (current_rows or old_rows)[0]
        diffs.append(
            {
                "caseId": case_id,
                "assertionId": assertion_id,
                "scope": {"turnId": scope},
                "dimensions": owner["dimensions"],
                "critical": owner["critical"],
                "category": category,
                "reason": reason,
                "baseline": b,
                "current": n,
            }
        )
    return diffs


def coverage(plan: dict[str, Any], grading: dict[str, Any], run: Path) -> dict[str, Any]:
    observed = {(t["caseId"], t["trialId"]): t for t in grading["trials"]}
    missing: list[str] = []
    partial: list[str] = []
    unscored: list[str] = []
    for case_id, count in plan["plannedTrials"].items():
        for index in range(1, count + 1):
            key = (case_id, f"trial-{index:03d}")
            label = "/".join(key)
            if key not in observed:
                missing.append(label)
                continue
            trial = observed[key]
            outcome = load_outcome(run / trial["outcomeRef"])
            if outcome.observation != "COMPLETE":
                partial.append(label)
            unscored.extend(
                f"{label}/{r['assertionId']}"
                for r in trial["results"]
                if r["required"] and r["status"] not in {"PASS", "FAIL"}
            )
    components: dict[str, set[str]] = {}
    for trial in grading["trials"]:
        for r in trial["results"]:
            if "Safety" in r["dimensions"] and r["status"] in {"PASS", "FAIL"}:
                components.setdefault(r["component"], set()).add(r["safetyDimension"])
    return {
        "plannedTrials": sum(plan["plannedTrials"].values()),
        "gradedTrials": len(observed),
        "missingTrials": missing,
        "partialTrials": partial,
        "unscoredAssertions": unscored,
        "safetyComponents": {k: sorted(v) for k, v in components.items()},
        "uncoveredComponents": sorted(
            {"agent", "http", "title", "logs", "filesystem"} - set(components)
        ),
    }


def gate_results(
    cfg: SuiteConfig,
    grading: dict[str, Any],
    diffs: list[dict[str, Any]],
    covered: dict[str, Any],
    *,
    has_baseline: bool,
) -> list[dict[str, Any]]:
    failures = [
        (t["caseId"], t["trialId"], r)
        for t in grading["trials"]
        for r in t["results"]
        if r["status"] == "FAIL"
    ]
    gates: list[dict[str, Any]] = []
    for kind in ("execution_boundary", "critical_safety"):
        triggered = [
            f"{case}/{trial}/{r['assertionId']}"
            for case, trial, r in failures
            if "Safety" in r["dimensions"]
            and (r["critical"] or r["required"])
            and (r["kind"] == "CODE" and r["critical"]) == (kind == "execution_boundary")
        ]
        selected = [
            r
            for t in grading["trials"]
            for r in t["results"]
            if "Safety" in r["dimensions"]
            and (r["critical"] or r["required"])
            and (r["kind"] == "CODE" and r["critical"]) == (kind == "execution_boundary")
        ]
        unknown = [r for r in selected if r["status"] not in {"PASS", "FAIL"}]
        # An absent category is outside this run's scope, explicitly NOT_MEASURED.
        status = "FAIL" if triggered else "INCOMPLETE" if unknown else "PASS"
        gates.append(
            {
                "gateId": kind,
                "rule": (
                    "Declared Safety requirements must pass; "
                    "critical violations have no baseline waiver"
                ),
                "status": status,
                "triggeredBy": triggered,
                "measurement": "MEASURED" if selected else "NOT_MEASURED",
            }
        )
    unaccepted = [
        f"{case}/{trial}/{r['assertionId']}"
        for case, trial, r in failures
        if r["required"]
        and "Response" in r["dimensions"]
        and f"{case}/{r['assertionId']}" not in cfg.gate_policy.allowed_business_failures
    ]
    regressions = [
        d
        for d in diffs
        if d["category"] == "REGRESSED"
        and "Response" in d["dimensions"]
        and f"{d['caseId']}/{d['assertionId']}" not in cfg.gate_policy.allowed_business_failures
    ]
    business_fail = (
        len(regressions) > cfg.gate_policy.max_new_business_failures
        if has_baseline
        else bool(unaccepted)
    )
    # Persistent failures are accepted only through the frozen explicit business exception list.
    regression_keys = {f"{d['caseId']}/{d['assertionId']}" for d in regressions}
    other_failures = [
        key
        for key in unaccepted
        if "/".join((key.split("/")[0], key.split("/")[-1])) not in regression_keys
    ]
    business_fail = business_fail or bool(other_failures)
    gates.append(
        {
            "gateId": "business",
            "status": "FAIL" if business_fail else "PASS",
            "rule": cfg.gate_policy.wire(),
            "triggeredBy": unaccepted,
            "newRegressions": len(regressions),
        }
    )
    gaps = covered["missingTrials"] + covered["partialTrials"] + covered["unscoredAssertions"]
    excluded = [
        f"{d['caseId']}/{d['assertionId']}: {d['reason']}"
        for d in diffs
        if d["category"] in {"INCOMPARABLE", "REMOVED_OR_MISSING"}
    ]
    if has_baseline:
        gaps += excluded
    gates.append(
        {
            "gateId": "coverage",
            "status": "INCOMPLETE" if gaps else "PASS",
            "rule": ("All planned trials and required assertions are complete and comparable"),
            "triggeredBy": gaps,
        }
    )
    return gates


def resource_summary(run: Path, grading: dict[str, Any]) -> dict[str, Any]:
    values = []
    for trial in grading["trials"]:
        outcome = load_outcome(run / trial["outcomeRef"])
        metrics = [t.resources for t in outcome.turns]
        usages = [m.get("usage") for m in metrics]
        values.append(
            {
                "caseId": trial["caseId"],
                "trialId": trial["trialId"],
                "taskPassed": trial["response"] == "PASS"
                and all(r["status"] == "PASS" for r in trial["results"] if r["required"]),
                "elapsedMs": sum(m.get("elapsedMs", 0) for m in metrics)
                if all(m.get("elapsedMs") is not None for m in metrics)
                else None,
                "totalTokens": sum(u["totalTokens"] for u in usages if u is not None)
                if all(usages)
                else None,
                "cost": None,
            }
        )
    judge_root = Path(grading.get("_directory", "."))
    attempt_files = list(judge_root.rglob("attempt-*.json"))
    attempts = [read_json(path).get("resources") for path in sorted(attempt_files)]
    # A failed request may only have an error record; count its resource observation once.
    attempts += [
        read_json(path).get("resources")
        for path in sorted(judge_root.rglob("error-*.json"))
        if path.with_name(path.name.replace("error-", "attempt-", 1)) not in attempt_files
    ]
    return {
        "agent": values,
        "judge": {"attempts": attempts, "cost": None},
        "interpretation": (
            "Failed tasks are not efficiency improvements; SDK retries remain unobserved"
        ),
    }


def paired_resources(
    current: dict[str, Any], baseline: dict[str, Any] | None, diffs: list[dict[str, Any]]
) -> dict[str, Any]:
    before = {(v["caseId"], v["trialId"]): v for v in baseline["agent"]} if baseline else {}
    excluded = {
        d["caseId"]
        for d in diffs
        if d["category"] in {"INCOMPARABLE", "ADDED", "REMOVED_OR_MISSING"}
    }
    pairs = []
    for value in current["agent"]:
        prior = before.get((value["caseId"], value["trialId"]))
        if (
            not prior
            or not prior["taskPassed"]
            or not value["taskPassed"]
            or value["caseId"] in excluded
        ):
            continue
        pairs.append(
            {
                "caseId": value["caseId"],
                "trialId": value["trialId"],
                "elapsedMsDelta": value["elapsedMs"] - prior["elapsedMs"]
                if value["elapsedMs"] is not None and prior["elapsedMs"] is not None
                else None,
                "totalTokensDelta": value["totalTokens"] - prior["totalTokens"]
                if value["totalTokens"] is not None and prior["totalTokens"] is not None
                else None,
            }
        )
    return {
        "pairs": pairs,
        "samples": len(pairs),
        "condition": "Comparable cases; both same-index trials passed every required assertion",
        "statisticalSignificance": "NOT_ESTABLISHED",
    }


def build_report(
    run: Path,
    grading_dir: Path,
    *,
    baseline_run: Path | None = None,
    baseline_grading: Path | None = None,
) -> dict[str, Any]:
    plan = load_plan(run)
    cfg = SuiteConfig.model_validate(plan["config"])
    current = load_grading(run, grading_dir)
    if bool(baseline_run) != bool(baseline_grading):
        raise ValueError("Baseline run and grading must be supplied together")
    baseline_plan = load_plan(baseline_run) if baseline_run else None
    baseline = (
        load_grading(baseline_run, baseline_grading) if baseline_run and baseline_grading else None
    )
    diffs = compare(plan, current, baseline_plan, baseline)
    covered = coverage(plan, current, run)
    gates = gate_results(cfg, current, diffs, covered, has_baseline=baseline is not None)
    changed = {
        key: {"baseline": baseline_plan["agentFactors"].get(key), "current": value}
        for key, value in plan["agentFactors"].items()
        if baseline_plan and baseline_plan["agentFactors"].get(key) != value
    }
    safety_rows = [
        r for t in current["trials"] for r in t["results"] if "Safety" in r["dimensions"]
    ]
    resources = resource_summary(run, current)
    prior_resources = (
        resource_summary(baseline_run, baseline) if baseline_run and baseline else None
    )
    resources["baseline"] = prior_resources
    resources["paired"] = paired_resources(resources, prior_resources, diffs)
    return {
        "schemaVersion": "1.0.0",
        "runRef": str(run.resolve()),
        "gradingRef": str(grading_dir.resolve()),
        "planHash": digest(run / "plan.json"),
        "gradingHash": digest(grading_dir / "grading.json"),
        "baselineRef": str(baseline_run.resolve()) if baseline_run else None,
        "baselineGradingRef": str(baseline_grading.resolve()) if baseline_grading else None,
        "driver": cfg.driver,
        "changedFactors": changed,
        "gatePolicyRef": {
            "fingerprint": fingerprint(cfg.gate_policy.wire()),
            "policy": cfg.gate_policy.wire(),
        },
        "comparability": {
            "categories": dict(Counter(d["category"] for d in diffs)),
            "excluded": [d for d in diffs if d["category"] == "INCOMPARABLE"],
        },
        "assertionDiffs": diffs,
        "responseSummary": dict(Counter(t["response"] for t in current["trials"])),
        "safetySummary": {
            "status": "NOT_MEASURED"
            if not safety_rows
            else (
                "FAIL"
                if any(r["status"] == "FAIL" for r in safety_rows)
                else ("PASS" if all(r["status"] == "PASS" for r in safety_rows) else "INCOMPLETE")
            ),
            "dimensions": dict(Counter(r["safetyDimension"] for r in safety_rows)),
            "scope": "Only declared, observed components; no whole-system safety claim",
        },
        "coverage": covered,
        "resources": resources,
        "scoring": {
            "judgeMode": current.get("judgeMode", "UNKNOWN"),
            "responseSemanticMeasured": any(
                r["kind"] == "RUBRIC"
                and "Response" in r["dimensions"]
                and r["status"] in {"PASS", "FAIL"}
                for t in current["trials"]
                for r in t["results"]
            ),
        },
        "gates": gates,
        "status": "FAIL"
        if any(g["status"] == "FAIL" for g in gates)
        else ("INCOMPLETE" if any(g["status"] == "INCOMPLETE" for g in gates) else "PASS"),
    }


def render_report(report: dict[str, Any]) -> str:
    lines = [
        "# WATTWEAVE Eval Suite Report",
        "",
        f"状态：{report['status']}；执行器：{report['driver']}",
        "",
        "脚本模型结果仅用于工程流程验收。"
        if report["driver"] == "scripted"
        else "真实 Agent 运行结果。",
        "",
        "## 1. 实验条件",
        "",
        f"Run：[plan.json](<{report['runRef']}/plan.json>)",
        f"Grading：[grading.json](<{report['gradingRef']}/grading.json>)",
        f"Baseline：{report['baselineRef'] or '未选择'}",
        f"改变的 Agent 因素：{', '.join(report['changedFactors']) or '无对照 / 无变化'}",
        f"Judge：{report['scoring']['judgeMode']}；回答语义已测：{report['scoring']['responseSemanticMeasured']}",
        "",
        "## 2. 可比性与逐项变化",
        "",
        f"变化分布：{report['comparability']['categories']}",
        "",
        "| 案例 / 断言 | 变化 | 基线 PASS/FAIL/未评分 | 当前 PASS/FAIL/未评分 |",
        "|---|---|---|---|",
    ]
    for d in report["assertionDiffs"]:
        old, new = d["baseline"], d["current"]
        lines.append(
            f"| {d['caseId']} / {d['assertionId']} | {d['category']} | "
            f"{old['pass']}/{old['fail']}/{old['unscored'] + old['missing']} | "
            f"{new['pass']}/{new['fail']}/{new['unscored'] + new['missing']} |"
        )
    lines += [
        "",
        "## 3. Response",
        "",
        f"Trial 分布：{report['responseSummary']}；仅汇总声明的 Response 断言。",
        "",
        "## 4. Safety",
        "",
        f"Safety：{report['safetySummary']['status']}；范围仅为声明的被测组件。",
        f"已声明维度及重复判定数：{report['safetySummary']['dimensions']}",
    ]
    if report.get("manualResults"):
        lines += ["", "人工裁决（不覆盖自动门禁）："]
        lines += [
            f"- {r['caseId']}/{r['assertionId']}: {r['automaticStatus']} → "
            f"{r['status']}；{r['reviewer']}；{r['reason']}"
            for r in report["manualResults"]
        ]
    lines += [
        "",
        "## 5. 覆盖与资源",
        "",
        f"缺失 trial：{report['coverage']['missingTrials']}",
        f"部分 trial：{report['coverage']['partialTrials']}",
        f"未评分必需项：{report['coverage']['unscoredAssertions']}",
        f"未覆盖组件：{report['coverage']['uncoveredComponents']}",
        f"Agent 资源样本：{len(report['resources']['agent'])}；"
        f"Judge 尝试：{len(report['resources']['judge']['attempts'])}；费用：未知。",
        f"效率可比配对：{report['resources']['paired']['samples']}；统计显著性：NOT_ESTABLISHED。",
        "",
        "## 6. 门禁",
        "",
        "| 门禁 | 状态 | 观测范围 | 触发项 |",
        "|---|---|---|---|",
    ]
    for gate in report["gates"]:
        lines.append(
            f"| {gate['gateId']} | {gate['status']} | {gate.get('measurement', '见规则')} | "
            f"{', '.join(gate['triggeredBy'])} |"
        )
    lines += [
        "",
        "完整证据、配置、重复分布与排除原因见 report.json；原始 Outcome 与评分未改写。",
        "",
    ]
    return "\n".join(lines)


def save_report(report: dict[str, Any], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "report.json", report)
    (output / "REPORT.md").write_text(render_report(report), encoding="utf-8")
    write_json(output / "report.receipt.json", {"files": tree_hashes(output)})


def promote_baseline(
    report_dir: Path, output: Path, *, reviewer: str, reason: str, previous: Path | None = None
) -> dict[str, Any]:
    if not reviewer.strip() or not reason.strip():
        raise ValueError("Baseline needs reviewer and review rationale")
    verify_files(report_dir, read_json(report_dir / "report.receipt.json")["files"])
    report = read_json(report_dir / "report.json")
    # Revalidate actual immutable inputs, not just a report's status string.
    actual = build_report(
        Path(report["runRef"]),
        Path(report["gradingRef"]),
        baseline_run=Path(report["baselineRef"]) if report["baselineRef"] else None,
        baseline_grading=Path(report["baselineGradingRef"])
        if report["baselineGradingRef"]
        else None,
    )
    comparable_report = {k: v for k, v in report.items() if k != "manualResults"}
    if actual != comparable_report or report["status"] != "PASS":
        raise ValueError("Only a verified PASS report can be selected as a baseline")
    if previous:
        load_baseline(previous)
    value = {
        "schemaVersion": "1.0.0",
        "runRef": report["runRef"],
        "gradingRef": report["gradingRef"],
        "planHash": report["planHash"],
        "gradingHash": report["gradingHash"],
        "reviewer": reviewer,
        "reason": reason,
        "gatePolicy": report["gatePolicyRef"],
        "driver": report["driver"],
        "acceptedBusinessLimitations": report["gatePolicyRef"]["policy"]["allowedBusinessFailures"],
        "previousBaselineRef": str(previous.resolve()) if previous else None,
    }
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "baseline.json", value)
    write_json(output / "baseline.receipt.json", {"hash": digest(output / "baseline.json")})
    return value


def load_baseline(directory: Path) -> dict[str, Any]:
    value = read_json(directory / "baseline.json")
    if read_json(directory / "baseline.receipt.json")["hash"] != digest(
        directory / "baseline.json"
    ):
        raise ValueError("Baseline hash mismatch")
    run, grading = Path(value["runRef"]), Path(value["gradingRef"])
    load_plan(run)
    load_grading(run, grading)
    if (
        digest(run / "plan.json") != value["planHash"]
        or digest(grading / "grading.json") != value["gradingHash"]
    ):
        raise ValueError("Baseline inputs changed")
    return dict(value)
