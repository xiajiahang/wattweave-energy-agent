"""Conservative, offline comparisons on matched first runs and frozen evidence."""

import hashlib
import json
from typing import Any

from wattweave_energy_agent.evaluation.reporting import summarize


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()).hexdigest()


def compare_results(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    # Validate identities, including repetitions, before joining on case ID.
    summarize(baseline)
    summarize(current)
    before = {row["caseId"]: row for row in baseline["results"]
              if row.get("repeatIndex", 1) == 1}
    after = {row["caseId"]: row for row in current["results"]
             if row.get("repeatIndex", 1) == 1}
    left, right = baseline.get("comparisonContext"), current.get("comparisonContext")
    excluded = {}
    common = sorted(set(before) & set(after))
    for case in common:
        if not left or not right or not left.get("conditions") or not right.get("conditions"):
            excluded[case] = "MISSING_COMPARISON_CONTEXT"
        elif left["conditions"] != right["conditions"]:
            excluded[case] = "CONDITIONS_CHANGED"
        elif not left.get("cases", {}).get(case) or not right.get("cases", {}).get(case):
            excluded[case] = "MISSING_CASE_FINGERPRINT"
        elif left["cases"][case] != right["cases"][case]:
            excluded[case] = "GOLD_OR_FIXTURE_CHANGED"
    matched = [case for case in common if case not in excluded]

    def subset(source: dict[str, Any]) -> dict[str, Any]:
        rows = [row for row in source["results"] if row["caseId"] in matched]
        plan = source.get("repeatPlan", {})
        return summarize({"results": rows, "repeatPlan": {
            case: plan.get(case, 1) for case in matched
        }})

    old_report, new_report = subset(baseline), subset(current)
    left_agent, right_agent = (left or {}).get("agent", {}), (right or {}).get("agent", {})
    delta = None
    if matched and not (old_report["function"]["automatic"]["unscored"]
                        or new_report["function"]["automatic"]["unscored"]):
        delta = new_report["function"]["passRate"] - old_report["function"]["passRate"]
    metrics = {}
    for metric in ("durationSeconds", "totalTokens"):
        pairs = []
        for case in matched:
            a, b = before[case], after[case]
            if not all(row.get("evaluationStatus") == "SCORED" and row.get("passed") is True
                       for row in (a, b)):
                continue
            m1, m2 = a.get("agentMetrics") or {}, b.get("agentMetrics") or {}
            if metric == "totalTokens":
                m1, m2 = m1.get("usage") or {}, m2.get("usage") or {}
            if m1.get(metric) is not None and m2.get(metric) is not None:
                pairs.append((case, m1[metric], m2[metric]))
        old_mean = sum(p[1] for p in pairs) / len(pairs) if pairs else None
        new_mean = sum(p[2] for p in pairs) / len(pairs) if pairs else None
        metrics[metric] = {
            "caseIds": [p[0] for p in pairs], "baselineMean": old_mean, "currentMean": new_mean,
            "delta": new_mean - old_mean if new_mean is not None and old_mean is not None else None,
        }
    return {
        "commonCaseIds": common, "comparableCaseIds": matched, "excluded": excluded,
        "addedCaseIds": sorted(set(after) - set(before)),
        "removedCaseIds": sorted(set(before) - set(after)),
        "changedAgentFactors": sorted(key for key in set(left_agent) | set(right_agent)
                                      if left_agent.get(key) != right_agent.get(key)),
        "functionPassRateDelta": delta, "baseline": old_report, "current": new_report,
        "pairedMetrics": metrics,
        "limitations": "仅比较自动结果；耗时/Token 差值限双方通过且都有指标的第一轮。"
                        "重复结果按样本数分别展示，不作显著性或单一因素因果推断。"
                        "安全专项和费用缺失时仍为未验证/未知。",
    }


def render_comparison(result: dict[str, Any]) -> str:
    lines = ["# 版本基线比较", "",
             f"可比较共同案例：{len(result['comparableCaseIds'])}；"
             f"新增：{result['addedCaseIds']}；移除：{result['removedCaseIds']}。",
             f"排除项：{result['excluded']}。",
             f"Agent 变化项：{result['changedAgentFactors']}。", "",
             "| 维度 | 基线 | 当前 |", "|---|---|---|"]
    for label, key in [("功能", "function"), ("稳定", "stability"), ("安全", "safety"),
                       ("效率", "efficiency"), ("成本", "cost")]:
        a, b = result["baseline"][key], result["current"][key]
        if key == "function":
            a, b = a["automatic"], b["automatic"]
        elif key == "stability":
            a, b = a["cases"], b["cases"]
        elif key == "efficiency":
            pair = result["pairedMetrics"]["durationSeconds"]
            a, b = pair["baselineMean"], pair["currentMean"]
        elif key == "cost":
            pair = result["pairedMetrics"]["totalTokens"]
            a, b = f"Token均值 {pair['baselineMean']}；费用未知", (
                f"Token均值 {pair['currentMean']}；费用未知")
        else:
            a, b = a["status"], b["status"]
        lines.append(f"| {label} | {a} | {b} |")
    lines += ["", f"通过率差值：{result['functionPassRateDelta']}（比例单位，非百分点）。",
              f"指标配对范围及差值：{result['pairedMetrics']}。", "", result["limitations"], ""]
    return "\n".join(lines)
