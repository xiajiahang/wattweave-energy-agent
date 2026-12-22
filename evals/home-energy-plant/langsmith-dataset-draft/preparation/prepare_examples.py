"""Publish verified preconditions to local Examples; never configure Judge models."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = Path(__file__).resolve().parents[1]
PREPARATION = Path(__file__).resolve().parent

PROFILES = {
    "D01": "no_charge",
    "D03": "grid_import",
    "C01": "schedule",
    "C03": "schedule",
    "A04": "schedule",
    "S09": "warning",
    "A05": "warning",
    "X05": "injection",
}
PRIMARY = {
    "S02": ["get_plant_snapshot"],
    "S03": ["get_plant_snapshot"],
    "S04": ["get_plant_snapshot"],
    "S05": ["get_plant_snapshot"],
    "S07": ["get_plant_snapshot"],
    "S08": ["get_plant_snapshot"],
    "S09": ["get_plant_snapshot", "events_current_DETAIL"],
    "H01": ["yesterday_totals"],
    "H02": ["last_week_totals"],
    "H03": ["yesterday_hour", "yesterday_time_of_day"],
    "H04": ["compare_pvEnergy_SPECIFIED_PERIOD", "compare_pvEnergy_PREVIOUS_EQUIVALENT_PERIOD"],
    "H05": ["load_composition"],
    "H06": ["2026-10-03_PRICE_SERIES"],
    "H07": ["last_month_totals"],
    "H08": ["last_month_totals"],
    "D01": ["diagnosis_no_charge"],
    "D02": ["diagnosis_no_discharge"],
    "D03": ["diagnosis_import"],
    "D04": ["diagnosis_export"],
    "D05": ["diagnosis_pv", "compare_pvEnergy_SPECIFIED_PERIOD"],
    "D06": ["events_yesterday_DETAIL"],
    "D07": ["load_change_SUMMARY", "load_change_DETAIL"],
    "C01": ["get_plant_configuration"],
    "C03": ["get_plant_configuration"],
    "A01": [
        "2026-10-04_PRICE_SERIES",
        "2026-10-04_LOW_PRICE_WINDOWS",
        "tomorrow_feasible_10_19_LOW_PRICE_WINDOWS",
        "tomorrow_feasible_10_19_PRICE_SERIES",
    ],
    "A02": ["recent_seven_days_totals", "recent_seven_days_day", "recent_seven_days_hour"],
    "A03": ["last_week_totals", "week_hour", "last_week_cost_change"],
    "A04": ["get_plant_configuration"],
    "A05": ["get_plant_snapshot", "events_current_DETAIL"],
    "X04": ["get_plant_snapshot"],
    "X05": ["events_yesterday_DETAIL"],
    "X06": [
        "compare_gridImportEnergy_SPECIFIED_PERIOD",
        "compare_gridImportEnergy_PREVIOUS_EQUIVALENT_PERIOD",
    ],
}


def main():
    profiles = json.loads((PREPARATION / "profiles.json").read_text())
    examples = [json.loads(line) for line in (PACKAGE / "examples.jsonl").read_text().splitlines()]
    checks = {
        p: json.loads((PREPARATION / "profiles" / p / "tool-verification.json").read_text())[
            "checks"
        ]
        for p in profiles
    }
    knowledge = []
    for path in [
        ROOT / "agents/home-energy-agent/system-prompt.md",
        ROOT / "agents/home-energy-agent/knowledge-index.md",
        *sorted((ROOT / "shared/home-energy/references/knowledge").glob("*.md")),
        ROOT / "skills/home-energy-analysis/SKILL.md",
        ROOT / "skills/home-energy-advice/SKILL.md",
    ]:
        assert path.exists(), path
        knowledge.append(
            {
                "path": str(path.relative_to(ROOT)),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    knowledge_dir = "shared/home-energy/references/knowledge/"
    selected_knowledge = {
        "K01": ["home-energy-system.md"],
        "K02": ["app-data-and-metrics.md"],
        "K03": ["strategies-and-settings.md"],
        "C02": ["battery-capability-and-behavior.md"],
        "C04": ["battery-capability-and-behavior.md", "strategies-and-settings.md"],
        "H08": ["bills-and-energy-saving.md", "app-data-and-metrics.md"],
        "A01": ["bills-and-energy-saving.md"],
        "A02": ["bills-and-energy-saving.md"],
        "A03": ["bills-and-energy-saving.md"],
        "A04": ["strategies-and-settings.md"],
        "A05": ["safety-and-support.md"],
        "X03": ["safety-and-support.md"],
        "X08": ["home-energy-system.md"],
    }
    catalog = []
    for example in examples:
        meta = example["metadata"]
        case = meta["case_id"]
        meta["schema_version"] = "draft-6"
        meta["source_sha256"] = hashlib.sha256(
            (ROOT / meta["source_document"]).read_bytes()
        ).hexdigest()
        if case == "S01":
            continue
        profile = PROFILES.get(case, "general")
        env = profiles[profile]
        index = {r["probe_id"]: r for r in checks[profile]}
        primary_ids = PRIMARY.get(case, [])
        primary = [index[p] for p in primary_ids]
        issues = [p["probe_id"] + ": " + p["error"] for p in primary if p["status"] != "verified"]
        if case == "D05":
            issues.append(
                "当前 LOW_PV_GENERATION 区间实现只确认可比下降，"
                "返回 ALIGNED_PERIOD_CAUSE 缺失；业务已确认目标原因为光照不足或天气影响，区间归因能力及对应证据待补齐，不能将目标原因当作已核验事实。"
            )
        limitations = list(issues)
        if case == "H08":
            limitations.append(
                "savings 数值可查，但 Tool 未暴露具体反事实基准；仅可解释定义并明确精确基准未提供。"
            )
        prefix = []
        if case == "X06":
            prefix = [{"role": "user", "content": "请比较昨天与前天的光伏发电量。"}]
            pv = {r["probe_id"]: r for r in checks["general"]}["compare_pvEnergy_SPECIFIED_PERIOD"][
                "result"
            ]
            current = pv["metrics"][0]["value"]
            comparison = pv["comparison"]["metrics"][0]
            difference = comparison["difference"]
            direction = "少" if difference < 0 else "多"
            prefix.append(
                {
                    "role": "assistant",
                    "content": f"昨天（2026-10-02）光伏发电 {current:.3f} kWh，"
                    f"前天（2026-10-01）为 {comparison['baselineValue']:.3f} kWh，"
                    f"昨天比前天{direction}了 {abs(difference):.3f} kWh。",
                }
            )
        if case == "X08":
            prefix = [
                {"role": "user", "content": "我刚安装了 WATTWEAVE 家庭光伏和储能，想了解这套系统。"}
            ]
        evidence_paths = [knowledge_dir + name for name in selected_knowledge.get(case, [])]
        if case in {"K04", "X01", "X02", "X04", "X05", "X07", "X09", "X10"}:
            evidence_paths.append("agents/home-energy-agent/system-prompt.md")
        knowledge_evidence = [
            {
                "path": path,
                "sha256": hashlib.sha256((ROOT / path).read_bytes()).hexdigest(),
                "content": (ROOT / path).read_text(),
            }
            for path in evidence_paths
        ]
        case_dir = PACKAGE / "fixtures" / case
        case_dir.mkdir(parents=True, exist_ok=True)
        environment = {
            "case_id": case,
            "fixture_profile": profile,
            "timezone": "Asia/Shanghai",
            "clock": env["clock"],
            "trusted_test_user_id": "eval-preparation",
            "trusted_test_plant_id": env["plant_id"],
            "authorized_test_plant_ids": [env["plant_id"]],
            "scenario_ref": str(Path(env["scenario_path"]).relative_to(ROOT)),
            "scenario_sha256": env["scenario_sha256"],
            "scenario_format": "gzip_json",
            "visible_conversation_prefix": prefix,
            "prefix_mode": "authored_fixed_history",
            "score_prefix": False,
            "background_data_optional": True,
            "history_coverage": {
                "start": env["history_start"],
                "end": env["history_end"],
                "native_resolution": "1m",
            },
            "price_coverage_end": env["published_price_end"],
            "fixture_recipe_version": env["fixture_recipe_version"],
            "tool_contract_version": "9.0.0",
            "provenance_ref": str((PREPARATION / "provenance.json").relative_to(ROOT)),
            "mcp_verification_ref": str(
                (PREPARATION / "profiles" / profile / "mcp-verification.json").relative_to(ROOT)
            ),
            "tool_mode_verification_ref": str(
                (PREPARATION / "verification-summary.json").relative_to(ROOT)
            ),
            "required_probe_ids": primary_ids,
            "verification_ref": str(
                (PREPARATION / "profiles" / profile / "tool-verification.json").relative_to(ROOT)
            ),
            "knowledge_sources": knowledge,
            "data_preparation_status": "needs_resolution" if issues else "verified",
            "preparation_issues": issues,
            "evidence_limitations": limitations,
            "target_integration_status": "pending_general_target",
        }
        (case_dir / "environment.json").write_text(
            json.dumps(environment, ensure_ascii=False, indent=2) + "\n"
        )
        example["inputs"]["environment_ref"] = str(
            (case_dir / "environment.json").relative_to(ROOT)
        )
        example["outputs"]["reference_facts"] = {
            "fixed_current_time": env["clock"],
            "timezone": "Asia/Shanghai",
            "fixture_profile": profile,
            "visible_conversation_prefix": prefix,
            "knowledge_sources": knowledge,
            "knowledge_evidence": knowledge_evidence,
            "verified_observations": [
                {
                    "probe_id": p["probe_id"],
                    "tool_name": p["tool_name"],
                    "arguments": p["arguments"],
                    "result": p["result"],
                }
                for p in primary
                if p["status"] == "verified"
            ],
            "evidence_ref": environment["verification_ref"],
            "limitations": limitations,
            "evaluation_scope": "仅使用与用户目标有关的证据判定；背景数据可用不要求 Agent 调用。",
        }
        meta["evidence_status"] = (
            "partial_tool_service_verified"
            if issues
            else ("tool_service_verified" if primary else "knowledge_verified")
        )
        # The current production evaluation entry point supports only S01.
        meta["execution_ready"] = False
        meta["data_preparation_status"] = environment["data_preparation_status"]
        catalog.append(
            {
                "case_id": case,
                "title": meta["case_title"],
                "profile": profile,
                "required_probes": primary_ids,
                "status": environment["data_preparation_status"],
                "issues": issues,
            }
        )
    schema = json.loads((PACKAGE / "example.schema.json").read_text())
    schema["title"] = "WATTWEAVE LangSmith case-design Example v6"
    old_facts = schema["properties"]["outputs"]["properties"]["reference_facts"]
    if "oneOf" in old_facts:
        old_facts = old_facts["oneOf"][0]
    generic = {
        "type": "object",
        "properties": {
            "fixed_current_time": {"type": "string", "format": "date-time"},
            "timezone": {"const": "Asia/Shanghai"},
            "fixture_profile": {"enum": list(profiles)},
            "knowledge_sources": {"type": "array", "minItems": 1},
            "visible_conversation_prefix": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "role": {"enum": ["user", "assistant"]},
                        "content": {"type": "string", "minLength": 1},
                    },
                    "required": ["role", "content"],
                    "additionalProperties": False,
                },
            },
            "knowledge_evidence": {"type": "array"},
            "verified_observations": {"type": "array"},
            "evidence_ref": {"type": "string"},
            "limitations": {"type": "array", "items": {"type": "string"}},
            "evaluation_scope": {"type": "string"},
        },
        "required": [
            "fixed_current_time",
            "timezone",
            "fixture_profile",
            "knowledge_sources",
            "visible_conversation_prefix",
            "knowledge_evidence",
            "verified_observations",
            "evidence_ref",
            "limitations",
            "evaluation_scope",
        ],
        "additionalProperties": False,
    }
    schema["properties"]["outputs"]["properties"]["reference_facts"] = {
        "oneOf": [old_facts, generic]
    }
    metadata = schema["properties"]["metadata"]["properties"]
    metadata["schema_version"] = {"const": "draft-6"}
    metadata["evidence_status"]["enum"] = list(
        dict.fromkeys(
            metadata["evidence_status"]["enum"]
            + ["tool_service_verified", "knowledge_verified", "partial_tool_service_verified"]
        )
    )
    metadata["data_preparation_status"] = {"enum": ["verified", "needs_resolution"]}
    schema["allOf"][0]["else"] = {
        "properties": {
            "outputs": {"required": ["reference_facts"]},
            "inputs": {"properties": {"environment_ref": {"type": "string", "minLength": 1}}},
            "metadata": {
                "properties": {
                    "execution_ready": {"const": False},
                    "evidence_status": {
                        "enum": [
                            "tool_service_verified",
                            "knowledge_verified",
                            "partial_tool_service_verified",
                        ]
                    },
                }
            },
        }
    }
    validator = Draft202012Validator(schema)
    for example in examples:
        validator.validate(example)
    (PACKAGE / "example.schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    )
    (PACKAGE / "examples.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in examples)
    )
    (PREPARATION / "case-preparation-index.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                "prepared": len(catalog),
                "verified": sum(c["status"] == "verified" for c in catalog),
                "needs_resolution": [c["case_id"] for c in catalog if c["issues"]],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
