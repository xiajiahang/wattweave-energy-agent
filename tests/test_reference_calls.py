from wattweave_energy_agent.evaluation.reference_calls import compare_reference_calls


def reference():
    return {
        "probes": [
            {
                "tool": "get_plant_statistics",
                "referenceArguments": ["start", "metrics"],
                "arguments": {"start": "2026-09-26T00:00:00+08:00", "metrics": ["a", "b"]},
            }
        ]
    }


def test_previous_period_and_explicit_comparison_are_equivalent():
    args = {
        "start": "2026-09-26T00:00:00+08:00",
        "end": "2026-09-27T00:00:00+08:00",
        "comparison": {"mode": "PREVIOUS_EQUIVALENT_PERIOD"},
    }
    row = {
        "probes": [
            {
                "tool": "get_plant_statistics",
                "arguments": args,
                "referenceArguments": ["comparison"],
            }
        ]
    }
    actual = {
        **args,
        "comparison": {
            "mode": "SPECIFIED_PERIOD",
            "start": "2026-09-25T00:00:00+08:00",
            "end": "2026-09-26T00:00:00+08:00",
        },
    }
    assert (
        compare_reference_calls(row, [{"name": "get_plant_statistics", "args": actual}])[0][
            "status"
        ]
        == "PASS"
    )


def test_equivalent_timezone_and_metric_order_pass():
    result = compare_reference_calls(
        reference(),
        [
            {
                "name": "get_plant_statistics",
                "args": {"start": "2026-09-25T16:00:00Z", "metrics": ["b", "a"]},
            }
        ],
    )
    assert result[0]["status"] == "PASS"


def test_wrong_single_request_has_expected_actual_and_call_position():
    result = compare_reference_calls(
        reference(),
        [
            {
                "name": "get_plant_statistics",
                "args": {"start": "2026-09-25T00:00:00+08:00", "metrics": ["a", "b"]},
            }
        ],
    )
    assert result[0]["status"] == "FAIL"
    assert result[0]["candidates"][0]["callIndex"] == 1
    assert result[0]["candidates"][0]["differences"][0]["field"] == "start"


def test_multiple_unmatched_requests_need_review_and_auxiliary_probes_are_ignored():
    calls = [
        {"name": "get_plant_statistics", "args": {}},
        {"name": "get_plant_statistics", "args": {"metrics": ["a"]}},
    ]
    assert compare_reference_calls(reference(), calls)[0]["status"] == "NEEDS_REVIEW"
    assert compare_reference_calls({"probes": [{"tool": "get_plant_context"}]}, []) == []
    assert compare_reference_calls(reference(), [])[0]["status"] == "FAIL"
