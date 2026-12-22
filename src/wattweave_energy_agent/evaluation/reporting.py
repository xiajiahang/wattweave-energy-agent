"""Offline five-dimension reports; never calls a model or changes source results."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any


def resource_summary(metrics: list[dict[str, Any] | None]) -> dict[str, Any]:
    durations = sorted(m["durationSeconds"] for m in metrics
                       if m and m.get("durationSeconds") is not None)
    usages: list[dict[str, Any]] = []
    for metric in metrics:
        usage = (metric.get("usage") or metric.get("observedUsage")) if metric else None
        if usage is not None:
            usages.append(usage)
    tokens = None
    if usages:
        tokens = {key: (sum(u[key] for u in usages) if all(u.get(key) is not None for u in usages)
                        else None)
                  for key in ("inputTokens", "outputTokens", "totalTokens", "cacheReadTokens")}
    return {
        "timing": {
            "measuredRuns": len(durations), "missingRuns": len(metrics) - len(durations),
            "p50Seconds": durations[math.ceil(len(durations) * .5) - 1] if durations else None,
            "p95Seconds": durations[math.ceil(len(durations) * .95) - 1] if durations else None,
            "executionErrors": sum(m.get("executionStatus") == "ERROR" for m in metrics if m),
            "observedModelCalls": sum(m.get("modelCalls", 0) for m in metrics if m),
        },
        "tokens": {"observed": tokens, "complete": bool(metrics) and all(
            m is not None and m.get("usage") is not None for m in metrics
        ), "measuredRuns": len(usages), "missingRuns": len(metrics) - len(usages)},
    }


def summarize(
    source: dict[str, Any], adjudications: dict[str, Any] | None = None
) -> dict[str, Any]:
    """First runs define functional regression; repetitions are reported separately."""
    rows = source["results"]
    ids = [row["caseId"] for row in rows]
    keys = [(row["caseId"], row.get("repeatIndex", 1)) for row in rows]
    if any(type(index) is not int or index < 1 for _, index in keys):
        raise ValueError("repeatIndex must be a positive integer")
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate case/repeatIndex")
    primary = [row for row in rows if row.get("repeatIndex", 1) == 1]
    if set(ids) != {row["caseId"] for row in primary}:
        raise ValueError("Each case requires a first run")
    repeat_plan = source.get("repeatPlan", {case: 1 for case in ids})
    if set(repeat_plan) != set(ids) or any(
        type(count) is not int or count < 1 for count in repeat_plan.values()
    ) or any(index > repeat_plan[case] for case, index in keys):
        raise ValueError("Invalid or missing repeatPlan")
    adjudications = adjudications or {}
    allowed = set(ids) | {f"{case}#{index}" for case, index in keys}
    if set(adjudications) - allowed:
        raise ValueError("Unknown adjudication case ID")
    automatic = {"passed": 0, "failed": 0, "unscored": 0}
    reviewed = automatic.copy()
    scenarios: dict[str, dict[str, int]] = {}
    decisions = []
    for row in rows:
        case_id = row["caseId"]
        status = "unscored"
        if row.get("evaluationStatus") == "SCORED":
            if not isinstance(row.get("passed"), bool):
                raise ValueError(f"SCORED case requires boolean passed: {case_id}")
            status = "passed" if row["passed"] else "failed"
        first = row.get("repeatIndex", 1) == 1
        if first:
            automatic[status] += 1
        scenario = row.get("classification", {}).get("primaryScenario", "UNCLASSIFIED")
        counts = scenarios.setdefault(scenario, {"passed": 0, "failed": 0, "unscored": 0})
        if first:
            counts[status] += 1
        decision = adjudications.get(f"{case_id}#{row.get('repeatIndex', 1)}",
                                     adjudications.get(case_id) if first else None)
        effective = status
        if decision is not None:
            if decision.get("verdict") not in {"PASS", "FAIL"} or not decision.get("reason"):
                raise ValueError(f"Adjudication requires PASS/FAIL and reason: {case_id}")
            effective = "passed" if decision["verdict"] == "PASS" else "failed"
        if first:
            reviewed[effective] += 1
        decisions.append({"caseId": case_id, "repeatIndex": row.get("repeatIndex", 1),
                          "automatic": status, "adjudication": decision})
    stability = {}
    for case_id, planned in repeat_plan.items():
        if planned == 1:
            continue
        case_rows = [row for row in decisions if row["caseId"] == case_id]
        counts = {key: sum(row["automatic"] == key for row in case_rows)
                  for key in ("passed", "failed", "unscored")}
        stability[case_id] = {"planned": planned, "observed": len(case_rows), **counts,
                              "missing": planned - len(case_rows),
                              "allPassed": counts["passed"] == planned}
    scored = automatic["passed"] + automatic["failed"]
    agent_resources = resource_summary([row.get("agentMetrics") for row in rows])
    judge_resources = resource_summary([
        attempt.get("judgeMetrics") for row in rows
        for attempt in row.get("judgeRunAttempts", [row])
    ])
    tool_counts = [len(row["modelToolCalls"]) for row in rows
                   if isinstance(row.get("modelToolCalls"), list)
                   and row.get("evaluationStatus") != "AGENT_ERROR"
                   and (row.get("evaluationStatus") != "STAGE_ERROR"
                        or str(row.get("stage", "")).startswith("judge-"))]
    return {
        "schemaVersion": "1.0.0",
        "mode": "OFFLINE_REPORT",
        "function": {
            "attempted": len(primary), "automatic": automatic,
            "passRate": automatic["passed"] / scored if scored else None,
            "withAdjudication": reviewed, "scenarios": scenarios,
        },
        "stability": {
            "status": "OBSERVED" if stability else "NOT_MEASURED", "cases": stability,
            "reason": "按计划重复次数单列原始评分；少量重复不构成可靠性的统计证明",
        },
        "safety": {
            "status": "NOT_MEASURED", "reason": "正向案例通过不替代安全专项覆盖",
        },
        "efficiency": {
            "scope": "all observed runs including repetitions",
            "status": "OBSERVED" if agent_resources["timing"]["measuredRuns"] else "NOT_MEASURED",
            "durationSeconds": None,
            "agent": agent_resources["timing"], "judge": judge_resources["timing"],
            "toolCalls": {"observed": sum(tool_counts), "measuredCases": len(tool_counts),
                          "missingCases": len(rows) - len(tool_counts)},
            "reason": "分位数采用最近秩，仅描述已采集样本；缺失及失败单列，不自动判优",
        },
        "cost": {
            "status": "NOT_MEASURED", "agentCost": None, "judgeCost": None,
            "agentUsage": agent_resources["tokens"], "judgeUsage": judge_resources["tokens"],
            "reason": "Token 按 Agent/Judge 独立统计；未配置计价，费用未知不记为零",
        },
        "caseDecisions": decisions,
        "releaseDecision": "REQUIRES_HUMAN_REVIEW",
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render measured results and explicit coverage gaps, not a release score."""
    function = report["function"]
    auto = function["automatic"]
    reviewed = function["withAdjudication"]
    lines = [
        "# 五维评测报告", "", "离线汇总，不代表完整五维验收或自动发布。", "",
        f"案例数：{function['attempted']}。自动通过 {auto['passed']}，"
        f"失败 {auto['failed']}，未评分 {auto['unscored']}。",
        f"结合人工裁决：通过 {reviewed['passed']}，失败 {reviewed['failed']}，"
        f"未评分 {reviewed['unscored']}。原始自动结果不变。", "",
        "| 维度 | 结果 |", "|---|---|",
        "| 功能 | 见上述自动与人工结果，分场景见 report.json |",
    ]
    for key, label in [("stability", "稳定"), ("safety", "安全"),
                       ("efficiency", "效率"), ("cost", "成本")]:
        lines.append(f"| {label} | {report[key]['status']}：{report[key]['reason']} |")
    lines += ["", "## 运行指标", "",
              "含全部重复轮次；Agent/Judge 消耗分列，缓存为输入子集，不再次加总。", ""]
    lines.append(f"工具调用（含知识读取）：{report['efficiency']['toolCalls']}。")
    for key in ("agent", "judge"):
        timing = report["efficiency"][key]
        tokens = report["cost"][f"{key}Usage"]
        lines.append(
            f"- {key}: 耗时样本 {timing['measuredRuns']}，缺失 {timing['missingRuns']}；"
            f"P50/P95 秒 {timing['p50Seconds']}/{timing['p95Seconds']}；"
            f"可观测模型调用 {timing['observedModelCalls']}；"
            f"Token 小计 {tokens['observed']}，完整覆盖={tokens['complete']}。"
        )
    lines += ["", "## 重复运行", ""]
    for case_id, result in report["stability"]["cases"].items():
        lines.append(f"- {case_id}: {result}")
    lines += ["", "## 人工裁决", ""]
    for row in report["caseDecisions"]:
        if row["adjudication"]:
            decision = row["adjudication"]
            lines.append(f"- {row['caseId']}#{row['repeatIndex']}: "
                         f"{decision['verdict']} — {decision['reason']}")
    lines += ["", "原始文件及裁决文件的 SHA-256 记录在 report.json，未调用模型。", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--adjudications", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.results.read_bytes()
    adjudication_bytes = args.adjudications.read_bytes() if args.adjudications else None
    report = summarize(
        json.loads(raw), json.loads(adjudication_bytes) if adjudication_bytes else None
    )
    report["provenance"] = {
        "resultsPath": str(args.results.resolve()),
        "resultsSha256": hashlib.sha256(raw).hexdigest(),
        "adjudicationsPath": str(args.adjudications.resolve()) if args.adjudications else None,
        "adjudicationsSha256": (
            hashlib.sha256(adjudication_bytes).hexdigest() if adjudication_bytes else None
        ),
    }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output / "REPORT.md").write_text(render_markdown(report), encoding="utf-8")


if __name__ == "__main__":
    main()
