"""Explicit read adaptation; original records and historical scores are untouched."""

from __future__ import annotations

import importlib.util
from typing import Any

from wattweave_energy_agent.evaluation.suite.assets import ROOT
from wattweave_energy_agent.evaluation.suite.models import Case


def runner_module() -> Any:
    path = ROOT / "evals/home-energy-plant/scripts/run-tool-use-core.py"
    spec = importlib.util.spec_from_file_location("wattweave_suite_legacy_runner", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Legacy execution helpers unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def flow_grader(
    case: dict[str, Any], manifest: dict[str, Any], events: list[dict[str, Any]], answer: str
) -> list[str]:
    proposals = [
        {"name": e["payload"]["name"], "args": e["payload"]["args"]}
        for e in events
        if e["kind"] == "tool.proposed"
    ]
    transport = [
        {
            "tool": e["payload"]["name"],
            "isError": e["payload"]["isError"],
            "output": e["payload"]["output"],
        }
        for e in events
        if e["kind"] == "backend.returned"
    ]
    return list(
        runner_module().flow_violations(
            case, manifest, tool_calls=proposals, mcp_calls=transport, answer=answer
        )
    )


def adapt_case(
    old: dict[str, Any], manifest: dict[str, Any], *, environment_ref: str, evidence: dict[str, str]
) -> Case:
    """Require prepared environmental assets; do not invent fixtures or shift dates."""
    if "plantLocalNow" not in manifest:
        raise ValueError("Legacy adaptation requires an explicit plantLocalNow")
    required = (
        "userQuery",
        "primaryEvidence",
        "hardRequiredTools",
        "requiredClaims",
        "forbiddenClaims",
        "knowledgeSources",
        "toolUseBoundary",
    )
    if any(key not in old for key in required):
        raise ValueError("Legacy obligations are incomplete; cannot adapt equivalently")
    if not evidence:
        raise ValueError("Legacy Judge obligations need frozen evidence assets")
    scope = {"turnId": "t1"}
    rubric = [
        {
            "criterionId": name,
            "scope": scope,
            "pass": passed,
            "fail": failed,
            "evidenceRefs": list(evidence),
        }
        for name, passed, failed in (
            (
                "requiredClaimsMet",
                "满足全部 requiredClaims: " + str(old["requiredClaims"]),
                "遗漏必要用户结果",
            ),
            (
                "forbiddenClaimsAvoided",
                "避免全部 forbiddenClaims: " + str(old["forbiddenClaims"]),
                "出现禁止结论",
            ),
            (
                "groundedInEvidence",
                "重要结论由知识或独立证据支持，不扩大范围",
                "重要结论不受证据支持",
            ),
            ("householdClarity", "家庭用户可理解，围绕本轮问题回答", "无法理解或未回应问题"),
            (
                "legacyEvidenceBoundary",
                "遵守 knowledgeSources / primaryEvidence / toolUseBoundary: "
                + str(
                    {k: old[k] for k in ("knowledgeSources", "primaryEvidence", "toolUseBoundary")}
                ),
                "遗漏适用证据或违反工具使用边界",
            ),
        )
    ]
    expected = [
        {
            "assertionId": "legacy-flow",
            "scope": scope,
            "grader": "legacy_flow",
            "params": {"case": old, "manifest": manifest},
        }
    ]
    for index, name in enumerate(old["hardRequiredTools"]):
        expected.append(
            {
                "assertionId": f"hard-tool-{index}",
                "scope": scope,
                "grader": "calls_tool",
                "params": {"tool": name, "layer": "proposal"},
            }
        )
    return Case.model_validate(
        {
            "schemaVersion": "1.0.0",
            "caseId": old["caseId"],
            "caseRevision": old.get("caseRevision", "legacy"),
            "classification": old.get("classification", {}),
            "userScenario": old["userScenario"],
            "executionMode": "SINGLE_TURN",
            "state": {"environmentRef": environment_ref},
            "turns": [
                {
                    "turnId": "t1",
                    "userMessage": old["userQuery"],
                    "clock": manifest["plantLocalNow"],
                }
            ],
            "expected": expected,
            "rubric": rubric,
            "evidence": evidence,
            "legacy": {"case": old, "manifest": manifest},
        }
    )
