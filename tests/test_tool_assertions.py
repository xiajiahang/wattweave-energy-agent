from types import SimpleNamespace

from wattweave_energy_agent.evaluation.tool_assertions import tool_argument_check


def check(assertions, calls):
    return tool_argument_check(
        SimpleNamespace(outputs={"tool_calls": calls}),
        SimpleNamespace(outputs={"tool_assertions": assertions}),
    )


def test_nested_partial_matching_allows_extra_calls_and_arguments():
    assert (
        check(
            [{"tool": "diagnose", "arguments": {"time": {"kind": "NOW"}}}],
            [
                {"name": "other", "args": {}},
                {"name": "diagnose", "args": {"time": {"kind": "NOW", "zone": "x"}}},
            ],
        )["value"]
        == "pass"
    )


def test_wrong_value_or_missing_call_fails():
    expected = [{"tool": "diagnose", "arguments": {"type": "A"}}]
    assert check(expected, [{"name": "diagnose", "args": {"type": "B"}}])["value"] == "fail"
    assert check(expected, [])["value"] == "fail"


def test_no_assertions_are_not_passes():
    assert check(None, [])["value"] == "not_applicable"


def test_invalid_reference_and_missing_evidence_are_unscored():
    assert check([{"tool": "x"}], [])["value"] == "unscored"
    assert check([{"tool": "x", "arguments": {}}], None)["value"] == "unscored"


def test_boolean_does_not_match_numeric_value():
    assert (
        check([{"tool": "x", "arguments": {"v": 1}}], [{"name": "x", "args": {"v": True}}])["value"]
        == "fail"
    )
