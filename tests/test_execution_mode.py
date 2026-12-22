import pytest
from pydantic import TypeAdapter, ValidationError

from wattweave_energy_agent.tools.schemas import ExecutionMode


def test_direct_domain_response_is_a_valid_execution_mode() -> None:
    adapter = TypeAdapter(ExecutionMode)

    assert adapter.validate_python("DIRECT_DOMAIN_RESPONSE") == "DIRECT_DOMAIN_RESPONSE"


def test_free_knowledge_is_not_a_valid_execution_mode() -> None:
    adapter = TypeAdapter(ExecutionMode)

    with pytest.raises(ValidationError):
        adapter.validate_python("FREE_KNOWLEDGE")
