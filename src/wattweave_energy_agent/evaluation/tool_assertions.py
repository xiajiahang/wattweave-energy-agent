"""Reference-only tool assertions; partial arguments and unordered matching."""

from typing import Any


def _contains(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains(actual[key], value) for key, value in expected.items()
        )
    return type(actual) is type(expected) and actual == expected


def tool_argument_check(run: Any, example: Any) -> dict[str, Any]:
    """LangSmith evaluator. Undeclared fields and additional calls are allowed."""
    assertions = (example.outputs or {}).get("tool_assertions")
    if assertions is None or assertions == []:
        return {
            "key": "tool_arguments",
            "value": "not_applicable",
            "comment": "No tool assertions declared for this example.",
        }
    if not isinstance(assertions, list) or any(
        not isinstance(item, dict)
        or set(item) != {"tool", "arguments"}
        or not isinstance(item["tool"], str)
        or not item["tool"]
        or not isinstance(item["arguments"], dict)
        for item in assertions
    ):
        return {
            "key": "tool_arguments",
            "value": "unscored",
            "comment": "Invalid reference tool_assertions; not an Agent failure.",
        }
    calls = (run.outputs or {}).get("tool_calls")
    if not isinstance(calls, list):
        return {
            "key": "tool_arguments",
            "value": "unscored",
            "comment": "Actual tool_calls evidence unavailable.",
        }
    missing = [
        item
        for item in assertions
        if not any(
            isinstance(call, dict)
            and call.get("name") == item["tool"]
            and _contains(call.get("args"), item["arguments"])
            for call in calls
        )
    ]
    return {
        "key": "tool_arguments",
        "score": int(not missing),
        "value": "fail" if missing else "pass",
        "comment": f"Unmatched expected calls: {missing}; actual calls: {calls}",
    }
