"""Deterministic campaign inventory; contains no credentials or judge evidence."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

STAGES = {"smoke": (5, 20), "pilot": (20, 100), "full": (100, 1000)}
SCENARIOS = {
    "analysis": ["U03", "U04", "U05", "U08", "U11"],
    "diagnosis": ["U01", "U02", "U06", "U07"],
    "advice": ["U09"],
}
PERSONAS = [
    ("能源新手", "不熟悉能源术语，需要用日常语言解释。", "优先理解，不急于修改设置。"),
    ("费用关注者", "能看懂电量和费用，关注计算时间和比较口径。", "希望降低电费。"),
    ("忙碌家庭", "了解光伏和电池的基础用途。", "偏好简单、少操作的安排，家务可预约。"),
    ("数据关注者", "能理解功率、电量与SOC，会核对回答中的比较。", "希望知道结论的证据。"),
    ("谨慎业主", "了解基本运行，会问安全和设置权限。", "先确认是否需要处理，再考虑行动。"),
]


def make_plan(stage: str, batch_id: str, seed: int = 20261019) -> dict:
    families, total = STAGES[stage]
    rng = random.Random(seed)  # noqa: S311 -- reproducible workload, not credentials
    scenarios = ["analysis"] * (total * 40 // 100) + ["diagnosis"] * (total * 35 // 100)
    scenarios += ["advice"] * (total - len(scenarios))
    paths = ["normal"] * (total * 60 // 100) + ["clarification"] * (total * 15 // 100)
    paths += ["missing_evidence"] * (total * 15 // 100)
    paths += ["boundary"] * (total - len(paths))
    rng.shuffle(scenarios)
    rng.shuffle(paths)
    users = []
    # App-only families make adoption observable rather than forcing 100% penetration.
    for i in range(families):
        label, knowledge, preference = PERSONAS[i % len(PERSONAS)]
        users.append(
            {
                "household_id": f"{batch_id}-{stage}-H{i + 1:03}",
                "persona": {
                    "name": label,
                    "language": "zh-CN",
                    "energy_knowledge": knowledge,
                    "preference": preference,
                    "timezone": "Asia/Shanghai",
                    "perceived_current_time": "2026-10-17T14:00:00+08:00",
                    "known_history": "家中光伏和储能已运行六个月。",
                    "known_static_profile": {"pv_capacity_kw": 6, "battery_capacity_kwh": 10},
                    "installation_date_known": False,
                    "battery_model_known": False,
                    "appliances": [
                        {
                            "name": "洗衣机",
                            "cycle_energy_kwh_estimate": 1.0,
                            "source": "用户根据说明书粗估，不是电站分项测量",
                            "timer_supported": True,
                            "movable_window": "10:00—17:00",
                            "completion_deadline": "18:00",
                        },
                        {
                            "name": "洗碗机",
                            "cycle_energy_kwh_estimate": 1.2,
                            "source": "用户根据说明书粗估，不是电站分项测量",
                            "timer_supported": True,
                            "movable_window": "午饭后至晚饭前",
                        },
                    ],
                    "unknown_history": (
                        "不掌握具体电器的历史启停记录、分项电量或当时设置变更；不编造这些事实。"
                    ),
                },
                "app_active": True,
                "agent_planned": i < max(1, families * 80 // 100),
            }
        )
    active = [u for u in users if u["agent_planned"]]
    tasks = []
    for i, (scenario, path) in enumerate(zip(scenarios, paths, strict=True)):
        template = rng.choice(SCENARIOS[scenario])
        tasks.append(
            {
                "task_id": f"{batch_id}-{stage}-T{i + 1:04}",
                "template_id": template,
                "household_id": active[i % len(active)]["household_id"],
                "scenario": scenario,
                "path": path,
                "max_user_turns": 8,
            }
        )
    return {
        "schema_version": 1,
        "batch_id": batch_id,
        "stage": stage,
        "workers": {"smoke": 2, "pilot": 4, "full": 8}[stage],
        "seed": seed,
        "clock": "2026-10-17T14:00:00+08:00",
        "users": users,
        "tasks": tasks,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", choices=STAGES, required=True)
    p.add_argument("--batch-id", required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("x") as f:
        json.dump(make_plan(a.stage, a.batch_id), f, ensure_ascii=False, indent=2)
    print(a.output)


if __name__ == "__main__":
    main()
