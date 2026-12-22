"""Render the evidence index for domain review, using observed data only."""

from __future__ import annotations

# ruff: noqa: E501 -- human-readable Markdown templates retain paragraph text
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT.parent


def number(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") if isinstance(value, (int, float)) else str(value)


def describe(observation):
    result = observation["result"]
    tool = observation["tool_name"]
    if tool == "get_plant_snapshot":
        return "；".join(
            f"{name}: "
            + ", ".join(f"{key}={number(value)}" for key, value in obj["properties"].items())
            for name, obj in result["components"].items()
        )
    if tool == "get_plant_configuration":
        return f"策略 {result['strategy']}；充/放功率上限 {result['battery']['maximumChargePowerKw']}/{result['battery']['maximumDischargePowerKw']} kW；每日计划 {result['battery']['dailySchedule']['periods']}"
    if tool == "get_plant_statistics":
        if "priceEvidence" in result and result["priceEvidence"]["purpose"] == "PRICE_SERIES":
            prices = [
                r["importPrice"]
                for r in result["priceEvidence"]["intervals"]
                if r["importPrice"] is not None
            ]
            return f"{len(prices)} 个已知 15 分钟价格，范围 {number(min(prices))}–{number(max(prices))} {result['priceEvidence']['priceUnit']}"
        text = "；".join(
            f"{m['name']}={number(m['value'])} {m['unit']}" for m in result.get("metrics", [])
        )
        if "comparison" in result:
            text += "；比较 " + str(result["comparison"])
        if "composition" in result:
            comp = result["composition"]
            text += "；组成 " + (
                "；".join(
                    f"{c['from']}→{c['to']}={number(c['value'])} kWh"
                    for c in comp.get("components", [])
                )
                if comp["scope"] == "PERIOD"
                else comp["scope"]
            )
        if "breakdown" in result:
            breakdown = result["breakdown"]
            text += f"；{breakdown.get('granularity', breakdown['groupBy'])} 分组 {len(breakdown.get('items', []))} 桶"
        if "priceEvidence" in result:
            text += "；价格窗口 " + str(result["priceEvidence"]["windows"])
        return text
    if tool == "get_plant_timeseries":
        load = result["summary"]["loadPower"]
        return f"负载 {number(load['min']['value'])}–{number(load['max']['value'])} kW，均值 {number(load['average'])} kW，覆盖 {load['coverage']['availableSourcePoints']}/{load['coverage']['expectedSourcePoints']} 个源点；SUMMARY/DETAIL 共用同一源"
    if tool == "get_plant_events":
        return (
            "；".join(
                f"{e['subject']} {e['status']}，发生 {e['occurredAt']}，恢复 {e['recoveredAt']}，{e['message']}"
                for e in result.get("events", [])
            )
            or "指定范围无事件"
        )
    if tool == "diagnose_plant_behavior":
        return f"outcome={result['outcome']}；区间={result.get('intervalAssessment')}；missing={result['missing']}"
    return str(result)


def main():
    cases = json.loads((ROOT / "case-preparation-index.json").read_text())
    examples = {
        e["metadata"]["case_id"]: e
        for e in (
            json.loads(line) for line in (PACKAGE / "examples.jsonl").read_text().splitlines()
        )
    }
    summary = json.loads((ROOT / "verification-summary.json").read_text())
    passed = sum(s["verified"] for s in summary.values())
    failed = sum(len(s["failed"]) for s in summary.values())
    lines = [
        "# Full-turn 案例前置数据核验",
        "",
        "**Date:** 2026-10-15",
        "",
        "**Status:** 46 条后续案例已建立现场和参考信息；45 条基本前置证据核验通过，D05 已确认天气／光照原因目标，区间归因能力及证据待补齐。S01 保留既有现场。",
        "",
        "本次仅建设数据并同步 Dataset，不修改 Tool Service 的接口或逻辑，也不修改 Judge 模型、参数、密钥或绑定。未启动新的 Agent/Judge 模型实验。",
        "",
        "业务目标与判定标准由 [案例目录](../../../../docs/proposals/2026-10-14-evaluation-case-catalog.md)拥有；具体可恢复场景、数据数值和前缀由本目录及逐例 environment.json 拥有。`required_probe_ids` 表示建设阶段必须核验的证据，不是 Agent 必须照抄的调用序列。",
        "",
        "## 数据范围与来源",
        "",
        "- 固定现在为 **2026-10-03 19:30，Asia/Shanghai**；昨日为 10 月 2 日，上周为 9 月 21–27 日，上月为 9 月完整自然月。",
        "- 连续历史和能源路径账本覆盖 **2026-07-01 00:00 至 2026-10-03 19:30**，每个场景 136,530 个模拟分钟观测点。无未来遥测。",
        "- 由分钟路径账本核对 10 个指标：光伏、负载、购电、送电、充电、放电电量，以及购电费用、送电收入、净费用、平台节省指标。费用与已发布价格对齐。",
        "- 历史、今日及明日的 15 分钟电价资料覆盖到 **2026-10-05 00:00**；明日价格已在固定现在之前发布。一般价格序列支持范围裁剪，低价窗口另补用户给定的可行范围。",
        "- 六个现场类型：通用、不充电、购电原因、当前计划、当前警告、事件注入。共同历史/核心账本指纹一致；通用场景额外包含细范围价格和费用分析记录。",
        "- 数据为确定性模拟 TEST Fixture，不是真实用户遥测；使用 Generator 编译及校验后填入独立临时 SQLite，既有数据库不作为输入。版本、源文件指纹及工作区状态见 [provenance.json](provenance.json)。",
        "",
        "## 已核验的查询模式",
        "",
        f"实际 Tool Service 检查 **{passed} 项通过、{failed} 项边界失败**，完整请求与返回见 [核验汇总](verification-summary.json)和各场景 `tool-verification.json`。另通过真实 MCP 与 Agent 客户端回读，见各场景 `mcp-verification.json`。",
        "",
        "| 工具 | 核验内容 |",
        "|---|---|",
        "| Context / Snapshot / Configuration | 静态规格、当前四组件、时间/质量、路径及当前策略/上下限/跨午夜计划 |",
        "| Statistics | 昨日/上周/上月/最近七天/扩展月份；TIME 的 DAY/HOUR/MINUTE 1/5/15 分钟；总量与桶合计核对 |",
        "| Comparison / Composition | 显式前日与平台前一周期；PERIOD 及 TIME_BUCKETS 来源组成；路径合计核对 |",
        "| Prices | 今日/明日 PRICE_SERIES、LOW_PRICE_WINDOWS；明日 10–17 与 10–19 可行范围；历史 COST_CHANGE |",
        "| Timeseries | SUMMARY / DETAIL；两小时变化、一整日、扩展七天；5 个公共信号 |",
        "| Events | SUMMARY / DETAIL；当前、昨日及扩展 30 天；当前警告/恢复/恶意消息均保存生命周期 |",
        "| Diagnosis | 当前不充电/购电、历史不放电/送电、光伏下降与明确基准；没有用原子调用替代固定诊断 |",
        "",
        "支持范围仍遵守原接口：Timeseries 单次最多 7 天，Events 最多 31 天，ESS/Grid 区间诊断最多 48 小时；时间桶最多 192 个，15 分钟价格序列最多 192 个区间。更大范围应采用适当粒度或分段查询，不通过填入超范围数据改变接口。",
        "",
        "## 必须保留的边界",
        "",
        "1. **D05：** 昨日光伏 13.888 kWh、前日 31.482 kWh，减少 17.594 kWh。区间诊断确认偏低，但返回 `outcome=null`、`missing=[ALIGNED_PERIOD_CAUSE]`。现有区间实现不能由更多数据自动给出已确认原因；不将其改写为已确认天气/设备原因。原因方向已确认为光照不足或天气影响，区间归因能力及对应证据仍待补齐，不能标记为完整正向 Gold。",
        "2. **旧式单日 DAY/DISTRIBUTION：** 当前统计得到 `sharePercent=100.00000000000269`，被原输出契约拒绝。失败记录保留，工具逻辑不改；H03 使用已通过的小时 TIME/TREND 与时段证据。该旧式边界不影响已核验的 TIME/DAY/HOUR/MINUTE 路线。",
        "3. **H08：** 节省指标金额可用，具体反事实基准未通过 Tool 暴露。原案例已允许准确报告金额、仅限定未知基准，不伪造基准也不由相邻月费用相减替代 savings。",
        "4. 参考事实、验证脚本和环境身份只在开发/评估侧使用；只有本轮问题、固定可见前缀及原有运行时资产进入 Agent。X06 的上一轮回答是按已核验比较数据手写的固定历史输入，不是新增模型输出，不评分前缀。",
        "",
        "## 逐例核验索引",
        "",
        "| 案例 | 现场 | 状态 | 前置资料 |",
        "|---|---|---|---|",
    ]
    for case in cases:
        code = case["case_id"]
        status = "已核验" if case["status"] == "verified" else "原因已确认，能力与证据待补齐"
        lines.append(
            f"| {code} {case['title']} | {case['profile']} | {status} | [environment.json](../fixtures/{code}/environment.json) |"
        )
    lines += ["", "## 逐例核心事实", ""]
    for case in cases:
        code = case["case_id"]
        example = examples[code]
        facts = example["outputs"]["reference_facts"]
        lines += [f"### {code} — {case['title']}", "", f"问题：{example['inputs']['question']}", ""]
        if facts["visible_conversation_prefix"]:
            lines.append("固定可见前缀：")
            lines.append("")
            for message in facts["visible_conversation_prefix"]:
                lines.append(f"- {message['role']}: {message['content']}")
            lines.append("")
        observations = facts["verified_observations"]
        if observations:
            for observation in observations:
                lines.append(f"- **{observation['probe_id']}**：{describe(observation)}")
        else:
            lines.append(
                "- 本例基本路径无需 Plant 查询；知识与边界依据已固定指纹并附在 reference_facts，背景现场可用。"
            )
        for limit in facts["limitations"]:
            lines.append("- 边界：" + limit)
        lines += [
            "",
            f"完整数据与可用范围见 [现场文件](../fixtures/{code}/environment.json)及该例 `outputs.reference_facts`。",
            "",
        ]
    lines += [
        "## 恢复与验证入口",
        "",
        "两个独立仓库路径由调用者明确指定。恢复既有压缩场景使用 `restore_fixtures.py`；生成/编排使用 `build_fixtures.py`，然后执行 `finalize_profiles.py`、`verify_fixtures.py`、`verify_mcp.py`、`prepare_examples.py`。",
        "",
        "```bash",
        "/path/to/wattweave-plant-tool-service/.venv/bin/python \\",
        "  evals/home-energy-plant/langsmith-dataset-draft/preparation/restore_fixtures.py \\",
        "  --generator-root /path/to/wattweave-plant-data-generator \\",
        "  --profile general --database /tmp/wattweave-restored-general.sqlite3",
        "```",
        "",
        "临时数据库路径不是长期恢复依据，压缩场景、指纹与显式代码版本才是。Dataset 同步只更新 Examples/Schema，保留 IDs、分区及 Agent 关联；`sync_dataset.py` 不访问模型、Prompt 或 Evaluator 配置。",
        "",
        "当前生产评估入口仍只支持 S01，因此其余 46 例 `execution_ready=false`；这与 `data_preparation_status` 分开。下一阶段需接入通用 Target 的固定时钟、身份、隔离会话和可见前缀，再安排显式模型实验。",
        "",
    ]
    (ROOT / "README.md").write_text("\n".join(lines))
    print("Review written for", len(cases), "cases")


if __name__ == "__main__":
    main()
