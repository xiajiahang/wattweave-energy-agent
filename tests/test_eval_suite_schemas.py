"""Published Suite envelopes and finite grader schemas must not drift."""

from wattweave_energy_agent.evaluation.suite.assets import ROOT, read_json
from wattweave_energy_agent.evaluation.suite.grading import GRADERS
from wattweave_energy_agent.evaluation.suite.models import (
    AssertionResult,
    Case,
    Environment,
    Outcome,
    SuiteConfig,
)


def test_published_machine_contracts_match_current_protocol() -> None:
    schemas = ROOT / "evals/home-energy-plant/suite/schemas"
    for name, model in (
        ("case", Case),
        ("config", SuiteConfig),
        ("environment", Environment),
        ("outcome", Outcome),
        ("assertion-result", AssertionResult),
    ):
        assert read_json(schemas / f"{name}.schema.json") == model.model_json_schema(by_alias=True)
    assert read_json(schemas / "graders.schema.json") == {
        "schemaVersion": "1.0.0",
        "graders": {name: model.model_json_schema() for name, model in GRADERS.items()},
    }
