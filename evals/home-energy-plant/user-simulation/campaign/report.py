"""Render an evidence-linked report from collected batch metrics."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

LABELS = {
    "agent_penetration": "Agent用户渗透率",
    "task_success": "核心任务完成率",
    "task_review_coverage": "任务评分覆盖率",
    "answer_accuracy": "回答准确率",
    "answer_review_coverage": "回答审核覆盖率",
    "user_resolution": "用户问题解决率",
    "resolution_feedback_coverage": "解决反馈覆盖率",
    "suggestion_adoption": "可执行建议采纳率",
    "suggestion_feedback_coverage": "建议反馈覆盖率",
    "http_request_success": "HTTP请求成功率",
    "trace_coverage": "Trace采集覆盖率",
    "input_cache_ratio": "输入Token缓存占比",
    "cache_counter_coverage": "缓存计数覆盖率",
    "tool_success": "工具执行成功率",
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder", type=Path, required=True)
    a = p.parse_args()
    metrics = json.loads((a.folder / "metrics.json").read_text())
    reviews = {r["task_id"]: r for r in json.loads((a.folder / "reviews.json").read_text())}
    tasks = json.loads((a.folder / "task-index.json").read_text())
    lines = [
        f"# {metrics['batch_id']} / {metrics['stage']}",
        "",
        (
            f"计划 {metrics['planned_tasks']} 项任务，已启动 {metrics['started_tasks']} 项，"
            f"用户请求 {metrics['user_turns']} 轮。"
        ),
        "",
        "| 指标 | 分子 / 分母 | 结果 |",
        "|---|---:|---:|",
    ]
    for key, label in LABELS.items():
        row = metrics[key]
        result = f"{row['value']:.2%}" if row["value"] is not None else "缺失/不适用"
        lines.append(f"| {label} | {row['numerator']} / {row['denominator']} | {result} |")
    lines += [
        "",
        f"HTTP P95：{metrics['http_latency_seconds']['p95']} 秒。",
        f"业务模型费用：{metrics['business_model_cost_usd']} USD。",
        f"输入费用（含缓存输入）：{metrics.get('business_input_cost_usd')} USD；"
        f"输出费用：{metrics.get('business_output_cost_usd')} USD。",
        f"无事实陈述、不适用准确性评分的回答：{metrics.get('answer_not_applicable_count', 0)} 轮。",
        f"每项成功任务模型成本：{metrics['cost_per_successful_task_usd']} USD。",
        "",
        "## 任务与执行证据",
        "",
        "| 任务与目标 | 用户反馈 | 独立评分 | 执行Trace |",
        "|---|---|---|---|",
    ]
    for task in tasks:
        links = ", ".join(
            f"[第{i + 1}轮](https://smith.langchain.com/o/880d7faf-bc7c-5544-a162-5cba54b55c76/a/wattweave-energy-agent/projects/p/53b9ec86-3210-5e21-a3f7-891e67891f92/trace/{rid}/run/{rid})"
            for i, rid in enumerate(task["trace_ids"])
            if rid
        )
        verdict = reviews.get(task["task_id"], {}).get("task_success", "pending")
        goal = task.get("goal", "").replace("|", "／").replace("\n", " ")
        lines.append(f"| {task['task_id']}：{goal} | {task['status']} | {verdict} | {links} |")
    lines += ["", "原始分母、缺失项与费用范围见 metrics.json；用户反馈不替代独立评分。", ""]
    (a.folder / "report.md").write_text("\n".join(lines))
    print(a.folder / "report.md")


if __name__ == "__main__":
    main()
