"""Actual registered model schemas expose projection and precision choices."""
import pytest
from pydantic import ValidationError

from wattweave_energy_agent.tools.mcp_adapter import PlantMcpAdapter
from wattweave_energy_agent.tools.plant import PLANT_TOOLS, StatisticsBreakdownArg


def test_live_and_intercept_modes_expose_new_parameters():
    tools = {t.name: t for t in PlantMcpAdapter(object()).build_tools()}
    local = {t.name: t for t in PLANT_TOOLS}
    for name in ('get_plant_events', 'get_plant_timeseries'):
        assert 'responseMode' in tools[name].args
        assert 'SUMMARY' in tools[name].args['responseMode']['description']
        assert set(tools[name].args) == set(local[name].args)
    assert '15 minutes' in tools['get_plant_events'].args['cursor']['description']
    assert 'POINT' in tools['get_plant_events'].description


@pytest.mark.parametrize('payload', [
    dict(groupBy='TIME', focus='TREND', metric='loadEnergy', granularity='MINUTE'),
    dict(groupBy='TIME', focus='TREND', metric='loadEnergy', granularity='HOUR', bucketMinutes=5),
    dict(groupBy='DAY', focus='TREND', metric='loadEnergy', granularity='DAY'),
    dict(groupBy='TIME', focus='EXTREMES', metric='loadEnergy', granularity='HOUR'),
])
def test_ambiguous_time_granularity_rejected(payload):
    with pytest.raises(ValidationError):
        StatisticsBreakdownArg.model_validate(payload)


def test_explicit_minute_choice_accepted():
    result = StatisticsBreakdownArg.model_validate(dict(
        groupBy='TIME', focus='TREND', metric='loadEnergy', granularity='MINUTE', bucketMinutes=5))
    assert result.bucketMinutes == 5


def test_model_provider_schema_contains_nested_time_choices():
    from langchain_core.utils.function_calling import convert_to_openai_tool
    tools = {t.name: t for t in PlantMcpAdapter(object()).build_tools()}
    schema = convert_to_openai_tool(tools["get_plant_statistics"])["function"]["parameters"]
    assert schema["properties"]["breakdown"]["properties"]["bucketMinutes"]["enum"] == [1, 5, 15]
    assert schema["properties"]["breakdown"]["properties"]["granularity"]["enum"] == [
        "DAY", "HOUR", "MINUTE"
    ]
