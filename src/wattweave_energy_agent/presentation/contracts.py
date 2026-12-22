"""Independent presentation contract and deterministic snapshot projection."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ASSET = Path(__file__).resolve().parents[3] / "shared/home-energy/assets/presentation-schemas.json"
CONTRACT = json.loads(ASSET.read_text())
TOOL_NAMES = tuple(t["name"] for t in CONTRACT["tools"])
COMPONENTS = dict(zip(TOOL_NAMES, ("energy_trend", "energy_composition"), strict=True))
LABELS = CONTRACT["metricLabels"]


class PresentationError(ValueError):
    """Safe error suitable for the model, with no storage or identity details."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def validate(schema: dict[str, Any], value: Any) -> None:
    validator = Draft202012Validator(
        {**schema, "$defs": CONTRACT["$defs"]}, format_checker=FormatChecker()
    )
    error = next(validator.iter_errors(value), None)
    if error:
        raise PresentationError(
            "INVALID_SELECTION", "Use the declared parameters and valid selections."
        )


def language(messages: list[Any]) -> str:
    for m in reversed(messages):
        if getattr(m, "type", None) == "human":
            return "zh" if any("\u4e00" <= c <= "\u9fff" for c in str(m.content)) else "en"
    return "en"


def label(metric: str, lang: str) -> str:
    if metric not in LABELS:
        raise PresentationError(
            "COMPONENT_UNSUPPORTED", "Use the existing evidence in a text answer."
        )
    return str(LABELS[metric][0 if lang == "zh" else 1])


def available(name: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    if name == "get_plant_timeseries" and data.get("responseMode") == "DETAIL":
        selections = [
            {"metric": k}
            for k in data["summary"]
            if k in LABELS and any(p.get(k) is not None for p in data["points"])
        ]
        if selections:
            result.append({"tool": "present_energy_trend", "selections": selections})
    if name == "get_plant_statistics":
        b = data.get("breakdown", {})
        comparison_items = data.get("comparison", {}).get("breakdown", {}).get("items", [])
        items = b.get("items", []) + comparison_items
        if (
            b.get("groupBy") == "TIME"
            and b.get("focus") == "TREND"
            and b.get("metric") in LABELS
            and b.get("items")
            and len({x["unit"] for x in items}) == 1
            and any(x["value"] is not None for x in items)
        ):
            result.append({"tool": "present_energy_trend", "selections": [{"metric": b["metric"]}]})
        price = data.get("priceEvidence", {})
        if price.get("purpose") == "PRICE_SERIES" and any(
            i["importPrice"] is not None for i in price.get("intervals", [])
        ):
            result.append(
                {"tool": "present_energy_trend", "selections": [{"metric": "importPrice"}]}
            )
        composition = data.get("composition", {})
        if composition.get("status") == "READY" or any(
            b.get("status") == "READY" for b in composition.get("buckets", [])
        ):
            result.append({"tool": "present_energy_composition"})
    return result


def project(name: str, data: dict[str, Any], args: dict[str, Any], lang: str) -> dict[str, Any]:
    """Project only facts that were returned to the model; no queries/calculation."""
    if name == "present_energy_composition":
        c = data.get("composition", {})
        if c.get("scope") == "TIME_BUCKETS":
            if not any(b["status"] == "READY" for b in c["buckets"]):
                raise PresentationError("DATA_UNAVAILABLE", "Attribution unavailable.")
            buckets = []
            for b in c["buckets"]:
                paths = [{**p, "label": path_label(p, lang)} for p in b["components"]]
                buckets.append(
                    {
                        "start": b["start"],
                        "end": b["end"],
                        "status": b["status"],
                        "totalValue": b["totalValue"],
                        "components": paths,
                    }
                )
            return copy.deepcopy(
                {
                    "period": data["period"],
                    "chartKind": "COMPOSITION_STACK",
                    "metric": c["metric"],
                    "label": label(c["metric"], lang),
                    "unit": c["unit"],
                    "granularity": c["granularity"],
                    "buckets": buckets,
                }
            )
        if c.get("status") != "READY":
            raise PresentationError(
                "DATA_UNAVAILABLE", "Attribution is unavailable. Use available text evidence."
            )
        nodes = {
            "PV": ("光伏", "Solar"),
            "GRID": ("电网", "Grid"),
            "ESS": ("电池", "Battery"),
            "LOAD": ("家庭负载", "Household load"),
        }
        paths = [
            {
                **p,
                "label": " → ".join(nodes[p[k]][0 if lang == "zh" else 1] for k in ("from", "to")),
            }
            for p in c["components"]
        ]
        return copy.deepcopy(
            {
                "period": data["period"],
                "metric": c["metric"],
                "label": label(c["metric"], lang),
                "unit": c["unit"],
                "totalValue": c["totalValue"],
                "components": paths,
            }
        )
    metrics = [s["metric"] for s in args["series"]]
    caps = available("get_plant_timeseries" if "summary" in data else "get_plant_statistics", data)
    allowed: list[dict[str, str]] = next((c["selections"] for c in caps if c["tool"] == name), [])
    if len(set(metrics)) != len(metrics) or any({"metric": m} not in allowed for m in metrics):
        raise PresentationError(
            "INVALID_SELECTION", "Select unique metrics from presentation.available."
        )
    if "summary" in data:
        if data.get("responseMode") != "DETAIL":
            raise PresentationError(
                "DETAIL_REQUIRED", "Query a focused DETAIL interval only if a chart is needed."
            )
        units = {data["summary"][m]["unit"] for m in metrics}
        if len(units) != 1:
            raise PresentationError(
                "INCOMPATIBLE_SERIES", "Use separate charts for different units."
            )
        series = [
            {
                "metric": m,
                "label": label(m, lang),
                "unit": data["summary"][m]["unit"],
                "coverage": data["summary"][m]["coverage"],
                "points": [{"time": p["time"], "value": p.get(m)} for p in data["points"]],
            }
            for m in metrics
        ]
        payload = {
            "period": data["period"],
            "chartKind": "POINT_LINE",
            "sampling": data["sampling"],
            "series": series,
        }
    else:
        price = data.get("priceEvidence", {})
        if metrics == ["importPrice"] and price.get("purpose") == "PRICE_SERIES":
            return copy.deepcopy(
                {
                    "period": data["period"],
                    "chartKind": "PRICE_STEP",
                    "label": label("importPrice", lang),
                    "currency": price["currency"],
                    "unit": price["priceUnit"],
                    "status": price["status"],
                    "intervalMinutes": 15,
                    "intervals": [
                        {
                            "start": p["start"],
                            "end": p["end"],
                            "value": p["importPrice"],
                            **({"publishedAt": p["publishedAt"]} if "publishedAt" in p else {}),
                        }
                        for p in price["intervals"]
                    ],
                }
            )
        b = data["breakdown"]
        if metrics != [b["metric"]]:
            raise PresentationError("INVALID_SELECTION", "Select the single TIME/TREND metric.")
        comparison = data.get("comparison", {})
        if "alignment" in comparison and "breakdown" in comparison:
            baseline = comparison["breakdown"]
            if baseline["metric"] != b["metric"] or baseline["granularity"] != b["granularity"]:
                raise PresentationError("INCOMPATIBLE_SERIES", "Comparison granularity must match.")
            rows = []
            for pair in comparison["alignment"]["pairs"]:
                row = {}
                for key, source, index in [
                    ("target", b, pair["targetIndex"]),
                    ("baseline", baseline, pair["baselineIndex"]),
                ]:
                    if index is not None and not 0 <= index < len(source["items"]):
                        raise PresentationError(
                            "INVALID_SELECTION", "Invalid comparison alignment."
                        )
                    item = source["items"][index] if index is not None else None
                    row[key] = {k: item[k] for k in ("start", "end", "value")} if item else None
                rows.append(row)
            return copy.deepcopy(
                {
                    "period": data["period"],
                    "baselinePeriod": comparison["baselinePeriod"],
                    "chartKind": "COMPARISON_BAR",
                    "alignment": "PERIOD_OFFSET",
                    "metric": b["metric"],
                    "label": label(b["metric"], lang),
                    "unit": b["items"][0]["unit"],
                    "granularity": b["granularity"],
                    "rows": rows,
                }
            )
        payload = {
            "period": data["period"],
            "chartKind": "BUCKET_BAR",
            "granularity": b["granularity"],
            "series": [
                {
                    "metric": b["metric"],
                    "label": label(b["metric"], lang),
                    "unit": b["items"][0]["unit"],
                    "buckets": [{k: p[k] for k in ("start", "end", "value")} for p in b["items"]],
                }
            ],
        }
        if "bucketMinutes" in b:
            payload["bucketMinutes"] = b["bucketMinutes"]
    return copy.deepcopy(payload)


def path_label(path: dict[str, Any], lang: str) -> str:
    names = {
        "PV": ("光伏", "Solar"),
        "GRID": ("电网", "Grid"),
        "ESS": ("电池", "Battery"),
        "LOAD": ("家庭负载", "Household load"),
    }
    return " → ".join(names[path[k]][0 if lang == "zh" else 1] for k in ("from", "to"))
