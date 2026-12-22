"""The LangChain Tool surface must mirror the normative v6 model inputs."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from wattweave_energy_agent.tools.plant import PLANT_TOOLS


def _contract_document() -> dict:
    path = Path(__file__).parents[1] / "shared/home-energy/assets/tool-schemas.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _contract_tools() -> dict[str, dict]:
    payload = _contract_document()
    return {tool["name"]: tool for tool in payload["tools"]}


def _validator(schema: dict) -> Draft202012Validator:
    payload = _contract_document()
    return Draft202012Validator(
        {**schema, "$defs": payload["$defs"]},
        format_checker=FormatChecker(),
    )


def _resolved_model_property(tool_name: str, property_name: str) -> dict:
    tool = next(tool for tool in PLANT_TOOLS if tool.name == tool_name)
    assert tool.args_schema is not None
    schema = tool.args_schema.model_json_schema()
    prop = schema["properties"][property_name]
    branch = (prop.get("anyOf") or [prop])[0]
    if "$ref" not in branch:
        return branch
    return schema["$defs"][branch["$ref"].removeprefix("#/$defs/")]


def test_v6_tool_set_replaces_legacy_property_interfaces() -> None:
    names = {tool.name for tool in PLANT_TOOLS}
    assert names == {
        "get_plant_context",
        "get_plant_snapshot",
        "get_plant_configuration",
        "get_plant_timeseries",
        "get_plant_events",
        "get_plant_statistics",
        "diagnose_plant_behavior",
    }


def test_v6_contract_exposes_only_business_inputs_for_configuration_and_timeseries() -> None:
    document = _contract_document()
    contracts = _contract_tools()
    assert document["version"] == "9.0.0"
    assert contracts["get_plant_configuration"]["model_input_schema"]["properties"] == {}
    assert set(contracts["get_plant_timeseries"]["model_input_schema"]["properties"]) == {
        "signals",
        "start",
        "end",
        "responseMode",
    }
    assert "get_plant_properties" not in contracts
    assert "get_plant_property_history" not in contracts


def test_v6_events_use_interval_subjects_and_bounded_lifecycle_output() -> None:
    contract = _contract_tools()["get_plant_events"]
    assert set(contract["model_input_schema"]["properties"]) == {
        "start",
        "end",
        "subjects",
        "levels",
        "statuses",
        "responseMode",
        "cursor",
    }
    validate = _validator(contract["output_schema"])
    period = {
        "start": "2026-09-23T00:00:00+08:00",
        "end": "2026-09-24T00:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "endExclusive": True,
    }
    event = {
        "level": "WARNING",
        "lifecycleKind": "INTERVAL",
        "type": "GRID_OUTAGE",
        "subject": "GRID",
        "occurredAt": "2026-09-22T23:50:00+08:00",
        "recoveredAt": None,
        "status": "ACTIVE",
        "message": "电网供电仍在中断。",
    }
    result = {
        "period": period,
        "asOf": "2026-09-23T12:00:00+08:00",
        "totalEvents": 1,
        "responseMode": "DETAIL",
        "nextCursor": None,
        "events": [event],
    }
    validate.validate(result)
    assert list(validate.iter_errors({**result, "events": [event] * 21}))


def test_v6_statistics_accepts_price_windows_without_future_energy_metrics() -> None:
    contract = _contract_tools()["get_plant_statistics"]
    validate = _validator(contract["model_input_schema"])
    request = {
        "start": "2026-09-24T18:00:00+08:00",
        "end": "2026-09-25T06:00:00+08:00",
        "priceAnalysis": "LOW_PRICE_WINDOWS",
    }
    validate.validate(request)
    assert list(validate.iter_errors({**request, "metrics": ["gridImportEnergy"]}))
    assert list(validate.iter_errors({**request, "maxPoints": 96}))


def test_v6_statistics_rejects_non_additive_distribution_metric() -> None:
    contract = _contract_tools()["get_plant_statistics"]
    validate = _validator(contract["model_input_schema"])
    request = {
        "start": "2026-09-01T00:00:00+08:00",
        "end": "2026-09-24T00:00:00+08:00",
        "metrics": ["pvEnergy"],
        "breakdown": {"groupBy": "DAY", "focus": "DISTRIBUTION", "metric": "pvEnergy"},
    }
    validate.validate(request)
    bad = {**request, "breakdown": {**request["breakdown"], "metric": "selfConsumptionRate"}}
    assert list(validate.iter_errors(bad))
    bad_net_cost = {**request, "breakdown": {**request["breakdown"], "metric": "netCost"}}
    assert list(validate.iter_errors(bad_net_cost))
    bad_trend = {
        **request,
        "breakdown": {"groupBy": "TIME_OF_DAY", "focus": "TREND", "metric": "pvEnergy"},
    }
    assert list(validate.iter_errors(bad_trend))


def test_v6_statistics_previous_period_comparison_and_bounded_price_output() -> None:
    contract = _contract_tools()["get_plant_statistics"]
    request = {
        "start": "2026-09-17T00:00:00+08:00",
        "end": "2026-09-24T00:00:00+08:00",
        "metrics": ["gridImportEnergy", "importCost"],
        "comparison": {"mode": "PREVIOUS_EQUIVALENT_PERIOD"},
        "priceAnalysis": "COST_CHANGE",
    }
    _validator(contract["model_input_schema"]).validate(request)
    invalid_cost_request = {**request, "metrics": ["importCost"]}
    assert list(_validator(contract["model_input_schema"]).iter_errors(invalid_cost_request))
    output = {
        "period": {
            "start": request["start"],
            "end": request["end"],
            "timezone": "Asia/Shanghai",
            "endExclusive": True,
        },
        "metrics": [
            {"name": "gridImportEnergy", "value": 12.0, "unit": "kWh"},
            {"name": "importCost", "value": 4.8, "unit": "CNY"},
        ],
        "comparison": {
            "baselinePeriod": {
                "start": "2026-09-10T00:00:00+08:00",
                "end": "2026-09-17T00:00:00+08:00",
                "timezone": "Asia/Shanghai",
                "endExclusive": True,
            },
            "metrics": [
                {
                    "name": "gridImportEnergy",
                    "baselineValue": 10.0,
                    "difference": 2.0,
                    "changePercent": 20.0,
                    "status": "READY",
                }
            ],
        },
        "priceEvidence": {
            "purpose": "COST_CHANGE",
            "status": "READY",
            "currency": "CNY",
            "priceUnit": "CNY/kWh",
            "knownThrough": request["end"],
            "windows": [
                {
                    "start": request["start"],
                    "end": request["end"],
                    "importPrice": 0.4,
                    "gridImportEnergy": 12.0,
                    "importCost": 4.8,
                }
            ],
        },
    }
    validate = _validator(contract["output_schema"])
    validate.validate(output)
    assert list(
        validate.iter_errors(
            {
                **output,
                "priceEvidence": {
                    **output["priceEvidence"],
                    "windows": output["priceEvidence"]["windows"] * 4,
                },
            }
        )
    )


def test_v6_interval_diagnosis_reports_bounded_time_scoped_assessment() -> None:
    contract = _contract_tools()["diagnose_plant_behavior"]
    validate = _validator(contract["output_schema"])
    period = {"start": "2026-09-23T20:00:00+08:00", "end": "2026-09-24T06:00:00+08:00"}
    key_period = {**period, "observedBehavior": "ESS charging was absent", "outcome": None}
    result = {
        "diagnosticType": "ESS_NOT_CHARGING",
        "time": {"target": {"kind": "INTERVAL", **period}},
        "outcome": None,
        "intervalAssessment": {
            "premise": "PARTIAL",
            "coverage": "COMPLEX",
            "keyPeriods": [key_period],
        },
        "findings": [],
        "missing": [],
    }
    validate.validate(result)
    assert list(
        validate.iter_errors(
            {
                **result,
                "intervalAssessment": {
                    **result["intervalAssessment"],
                    "keyPeriods": [key_period] * 6,
                },
            }
        )
    )


def test_registered_tools_match_canonical_model_visible_arguments() -> None:
    assert _contract_document()["version"] == "9.0.0"
    contracts = _contract_tools()

    assert {tool.name for tool in PLANT_TOOLS} == set(contracts)
    for tool in PLANT_TOOLS:
        model_schema = contracts[tool.name]["model_input_schema"]
        if "$ref" in model_schema:
            model_schema = _contract_document()["$defs"][
                model_schema["$ref"].removeprefix("#/$defs/")
            ]
        expected = set(model_schema["properties"])
        assert set(tool.args) == expected
        assert "plantId" not in tool.args
        assert "plant_id" not in tool.args


def test_context_output_is_a_closed_static_profile() -> None:
    validate = _validator(_contract_tools()["get_plant_context"]["output_schema"])
    profile = {
        "name": "My home",
        "timezone": "Europe/Berlin",
        "currency": "EUR",
        "systemSpecs": {"pvCapacityKw": 6, "essPowerKw": 5, "batteryCapacityKwh": 10},
    }
    validate.validate(profile)
    for field in ("plantId", "capabilities", "contractVersions", "ratings"):
        assert list(validate.iter_errors({**profile, field: {}}))
    for value in (-1, "10 kWh", True):
        invalid = {
            **profile,
            "systemSpecs": {**profile["systemSpecs"], "batteryCapacityKwh": value},
        }
        assert list(validate.iter_errors(invalid))
    assert list(validate.iter_errors({**profile, "systemSpecs": {}}))
    unknown = {**profile, "systemSpecs": {**profile["systemSpecs"], "rawCapacity": 10}}
    assert list(validate.iter_errors(unknown))
    validate.validate(
        {
            **profile,
            "currency": None,
            "systemSpecs": {
                "pvCapacityKw": None,
                "essPowerKw": None,
                "batteryCapacityKwh": None,
            },
        }
    )


def test_registered_tools_use_canonical_camelcase_names() -> None:
    by_name = {tool.name: set(tool.args) for tool in PLANT_TOOLS}

    assert by_name["get_plant_context"] == set()
    assert by_name["get_plant_snapshot"] == set()
    assert by_name["get_plant_configuration"] == set()
    assert by_name["get_plant_timeseries"] == {"signals", "start", "end", "responseMode"}
    assert by_name["get_plant_events"] == {
        "start",
        "end",
        "subjects",
        "levels",
        "statuses",
        "responseMode",
        "cursor",
    }
    assert by_name["get_plant_statistics"] == {
        "start",
        "end",
        "metrics",
        "comparison",
        "breakdown",
        "priceAnalysis",
        "composition",
    }
    assert by_name["diagnose_plant_behavior"] == {"diagnosticType", "time"}


def test_registered_tools_constrain_canonical_enums_and_comparison_shape() -> None:
    contracts = _contract_tools()
    by_name = {tool.name: tool.args for tool in PLANT_TOOLS}

    assert contracts["get_plant_configuration"]["model_input_schema"]["properties"] == {}
    assert by_name["get_plant_timeseries"]["signals"]["items"]["enum"] == [
        "pvPower",
        "loadPower",
        "gridPower",
        "batteryPower",
        "batterySoc",
    ]

    assert by_name["get_plant_events"]["subjects"]["anyOf"][0]["items"]["enum"] == [
        "PLANT",
        "PV",
        "GRID",
        "ESS",
        "LOAD",
    ]

    metrics = _resolved_model_property("get_plant_statistics", "metrics")["items"]["enum"]
    assert metrics == [
        "pvEnergy",
        "loadEnergy",
        "gridImportEnergy",
        "gridExportEnergy",
        "pvToGridEnergy",
        "essChargeEnergy",
        "essDischargeEnergy",
        "importCost",
        "exportRevenue",
        "netCost",
        "savings",
        "selfConsumptionRate",
        "selfSufficiencyRate",
        "pvUtilizationRate",
        "pvGain",
        "gridGain",
    ]


def test_statistics_comparison_is_not_an_untyped_object() -> None:
    typed_branch = _resolved_model_property("get_plant_statistics", "comparison")

    assert typed_branch.get("additionalProperties") is False
    assert set(typed_branch["properties"]) == {
        "mode",
        "start",
        "end",
    }


def test_aggregate_diagnosis_contract_accepts_observation_and_interval_time() -> None:
    contract = _contract_tools()["diagnose_plant_behavior"]
    validate = _validator(contract["model_input_schema"])

    validate.validate(
        {
            "diagnosticType": "ESS_NOT_CHARGING",
            "time": {
                "target": {
                    "kind": "OBSERVATION",
                    "observedAt": "2026-09-18T14:30:00+08:00",
                }
            },
        }
    )
    validate.validate(
        {
            "diagnosticType": "LOW_PV_GENERATION",
            "time": {
                "target": {
                    "kind": "INTERVAL",
                    "start": "2026-09-18T00:00:00+08:00",
                    "end": "2026-09-19T00:00:00+08:00",
                },
                "baseline": {
                    "start": "2026-09-17T00:00:00+08:00",
                    "end": "2026-09-18T00:00:00+08:00",
                },
            },
        }
    )


def test_aggregate_diagnosis_contract_rejects_mixed_time_target() -> None:
    contract = _contract_tools()["diagnose_plant_behavior"]
    validate = _validator(contract["model_input_schema"])
    errors = list(
        validate.iter_errors(
            {
                "diagnosticType": "ESS_NOT_CHARGING",
                "time": {
                    "target": {
                        "kind": "OBSERVATION",
                        "observedAt": "2026-09-18T14:30:00+08:00",
                        "start": "2026-09-18T14:00:00+08:00",
                        "end": "2026-09-18T15:00:00+08:00",
                    }
                },
            }
        )
    )

    assert errors


def test_aggregate_diagnosis_output_is_minimum_five_field_result() -> None:
    contract = _contract_tools()["diagnose_plant_behavior"]
    validate = _validator(contract["output_schema"])

    validate.validate(
        {
            "diagnosticType": "ESS_NOT_CHARGING",
            "time": {
                "target": {
                    "kind": "OBSERVATION",
                    "observedAt": "2026-09-18T14:30:00+08:00",
                }
            },
            "outcome": {
                "code": "SOC_UPPER_LIMIT_REACHED",
                "certainty": "CONFIRMED",
                "normality": "NORMAL",
                "recommendedActionCode": "MONITOR_OPERATION",
            },
            "findings": [
                {
                    "code": "ESS_NOT_CHARGING_OBSERVED",
                    "values": {
                        "direction": "IDLE",
                        "activePowerKw": 0,
                        "socPercent": 95,
                    },
                },
                {
                    "code": "SOC_UPPER_LIMIT_BINDING",
                    "values": {
                        "socPercent": 95,
                        "chargeCutoffSocPercent": 95,
                    },
                },
            ],
            "missing": [],
        }
    )


def test_aggregate_diagnosis_output_rejects_baseline_for_non_low_pv() -> None:
    contract = _contract_tools()["diagnose_plant_behavior"]
    validate = _validator(contract["output_schema"])
    errors = list(
        validate.iter_errors(
            {
                "diagnosticType": "ESS_NOT_CHARGING",
                "time": {
                    "target": {
                        "kind": "INTERVAL",
                        "start": "2026-09-18T00:00:00+08:00",
                        "end": "2026-09-19T00:00:00+08:00",
                    },
                    "baseline": {
                        "start": "2026-09-17T00:00:00+08:00",
                        "end": "2026-09-18T00:00:00+08:00",
                    },
                },
                "outcome": {
                    "code": "DATA_INSUFFICIENT",
                    "certainty": "UNKNOWN",
                    "normality": "UNKNOWN",
                    "recommendedActionCode": "REQUEST_MISSING_EVIDENCE",
                },
                "findings": [{"code": "DATA_QUALITY_LIMITATION", "values": {}}],
                "missing": ["BEHAVIOR_ASSESSMENT"],
            }
        )
    )

    assert errors


def test_signed_timeseries_rejects_removed_direction_signals_and_duplicates() -> None:
    validate = _validator(_contract_tools()["get_plant_timeseries"]["model_input_schema"])
    base = {"start": "2026-10-02T18:00:00+08:00", "end": "2026-10-02T20:00:00+08:00"}
    assert validate.is_valid({**base, "signals": ["gridPower", "batteryPower"]})
    for signals in (["gridImportPower"], ["batteryChargePower"], ["gridPower", "gridPower"]):
        assert not validate.is_valid({**base, "signals": signals})


def test_composition_contract_rejects_wrong_target_and_missing_required_paths() -> None:
    validate = _validator(_contract_tools()["get_plant_statistics"]["model_input_schema"])
    base = {"start": "2026-10-02T18:00:00+08:00", "end": "2026-10-02T20:00:00+08:00"}
    assert validate.is_valid(
        {
            **base,
            "metrics": ["loadEnergy"],
            "composition": {"metric": "loadEnergy", "scope": "PERIOD"},
        }
    )
    assert not validate.is_valid(
        {
            **base,
            "metrics": ["pvEnergy"],
            "composition": {"metric": "loadEnergy", "scope": "PERIOD"},
        }
    )
    composition = _validator({"$ref": "#/$defs/energyComposition"})
    # A ready load composition cannot replace battery-to-load with battery-to-Grid.
    assert not composition.is_valid(
        {
            "metric": "loadEnergy",
            "status": "READY",
            "unit": "kWh",
            "totalValue": 6,
            "components": [
                {"from": "PV", "to": "LOAD", "value": 0, "sharePercent": 0},
                {"from": "GRID", "to": "LOAD", "value": 2, "sharePercent": 100 / 3},
                {"from": "ESS", "to": "GRID", "value": 4, "sharePercent": 200 / 3},
            ],
        }
    )
