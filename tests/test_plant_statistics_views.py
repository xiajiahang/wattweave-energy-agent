"""Agent-visible statistics requests reject ambiguous or obsolete v5 shapes."""

import pytest
from pydantic import ValidationError

from wattweave_energy_agent.tools.plant import get_plant_statistics

BASE_INPUT = {
    "start": "2026-09-01T00:00:00+08:00",
    "end": "2026-09-08T00:00:00+08:00",
    "metrics": ["gridImportEnergy"],
}


def _validate(payload: dict) -> object:
    schema = get_plant_statistics.args_schema
    assert schema is not None
    return schema.model_validate(payload)


def test_previous_equivalent_period_needs_no_manual_baseline() -> None:
    result = _validate({**BASE_INPUT, "comparison": {"mode": "PREVIOUS_EQUIVALENT_PERIOD"}})
    assert result.comparison.start is None
    assert result.comparison.end is None


def test_published_low_price_windows_need_no_future_energy_metrics() -> None:
    result = _validate(
        {
            "start": BASE_INPUT["start"],
            "end": BASE_INPUT["end"],
            "priceAnalysis": "LOW_PRICE_WINDOWS",
        }
    )
    assert result.metrics is None


@pytest.mark.parametrize("field", ["view", "topK", "resolution", "maxPoints"])
def test_old_model_visible_output_controls_are_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        _validate({**BASE_INPUT, field: "old"})


def test_distribution_rejects_non_additive_rate() -> None:
    with pytest.raises(ValidationError):
        _validate(
            {
                **BASE_INPUT,
                "breakdown": {
                    "groupBy": "DAY",
                    "focus": "DISTRIBUTION",
                    "metric": "selfConsumptionRate",
                },
            }
        )


def test_breakdown_metric_must_be_requested() -> None:
    with pytest.raises(ValidationError):
        _validate(
            {
                **BASE_INPUT,
                "breakdown": {
                    "groupBy": "DAY",
                    "focus": "EXTREMES",
                    "metric": "pvEnergy",
                },
            }
        )


def test_cost_change_requires_historical_metrics_and_comparison() -> None:
    with pytest.raises(ValidationError):
        _validate({**BASE_INPUT, "priceAnalysis": "COST_CHANGE"})


def test_low_price_windows_rejects_future_energy_metrics() -> None:
    with pytest.raises(ValidationError):
        _validate({**BASE_INPUT, "priceAnalysis": "LOW_PRICE_WINDOWS"})


def test_composition_target_requires_matching_requested_metric() -> None:
    with pytest.raises(ValidationError):
        _validate({**BASE_INPUT, "composition": {"metric": "loadEnergy", "scope": "PERIOD"}})
    result = _validate(
        {
            **BASE_INPUT,
            "metrics": ["loadEnergy"],
            "composition": {"metric": "loadEnergy", "scope": "PERIOD"},
        }
    )
    assert result.composition.metric == "loadEnergy"


def test_low_price_windows_rejects_energy_composition() -> None:
    with pytest.raises(ValidationError):
        _validate(
            {
                "start": BASE_INPUT["start"],
                "end": BASE_INPUT["end"],
                "priceAnalysis": "LOW_PRICE_WINDOWS",
                "composition": {"metric": "loadEnergy", "scope": "PERIOD"},
            }
        )


def test_registered_parameter_descriptions_explain_enum_meanings() -> None:
    from wattweave_energy_agent.tools.plant import get_plant_timeseries

    description = get_plant_timeseries.args["signals"]["description"]
    assert "positive import/purchase, negative export/sale" in description
    assert "positive discharge, negative charge" in description
    assert "0–100" in description
    assert "Include metric in metrics" in get_plant_statistics.args["composition"]["description"]
    assert "NOT_READY" in get_plant_statistics.description
