"""Compare explicitly reviewed probe arguments, not an exact execution sequence."""

from datetime import UTC, datetime
from typing import Any


def _value(arguments: dict[str, Any], field: str) -> Any:
    if field == "comparison":
        comparison = arguments.get(field)
        if isinstance(comparison, dict):
            try:
                if comparison.get("mode") == "PREVIOUS_EQUIVALENT_PERIOD":
                    start = datetime.fromisoformat(arguments["start"])
                    end = datetime.fromisoformat(arguments["end"])
                    return {
                        "start": _normalize((start - (end - start)).isoformat(), "start"),
                        "end": _normalize(start.isoformat(), "end"),
                    }
                if comparison.get("mode") == "SPECIFIED_PERIOD":
                    return {key: _normalize(comparison[key], key) for key in ("start", "end")}
            except (KeyError, TypeError, ValueError):
                return comparison
    value: Any = arguments
    for part in field.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _normalize(value: Any, field: str) -> Any:
    if isinstance(value, str) and "T" in value:
        try:
            instant = datetime.fromisoformat(value)
            if instant.tzinfo:
                return instant.astimezone(UTC).isoformat()
        except ValueError:
            pass
    if field == "metrics" and isinstance(value, list):
        return sorted(value)
    return value


def compare_reference_calls(
    row: dict[str, Any], calls: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Only marked probes constrain calls; ambiguous multi-call alternatives need review."""
    results = []
    for probe_index, probe in enumerate(row.get("probes", []), 1):
        if "referenceArguments" not in probe:
            continue
        fields = probe["referenceArguments"]
        expected = probe.get("arguments", {})
        if not isinstance(fields, list) or any(
            not isinstance(field, str) or _value(expected, field) is None for field in fields
        ):
            raise ValueError("referenceArguments must name defined probe argument paths")
        candidates = []
        for index, call in enumerate(calls, 1):
            if call["name"] != probe["tool"]:
                continue
            differences = []
            for field in fields:
                wanted = _value(expected, field)
                actual = _value(call.get("args", {}), field)
                if _normalize(wanted, field) != _normalize(actual, field):
                    differences.append({"field": field, "expected": wanted, "actual": actual})
            candidates.append({"callIndex": index, "differences": differences})
        matched = any(not item["differences"] for item in candidates)
        status = "PASS" if matched else "NEEDS_REVIEW" if len(candidates) > 1 else "FAIL"
        results.append(
            {
                "probeIndex": probe_index,
                "tool": probe["tool"],
                "status": status,
                "expected": {field: _value(expected, field) for field in fields},
                "candidates": candidates,
                "reason": ""
                if matched
                else "POSSIBLE_ALTERNATIVE_PATH"
                if len(candidates) > 1
                else "ARGUMENT_MISMATCH"
                if candidates
                else "MISSING_REFERENCE_TOOL",
            }
        )
    return results
