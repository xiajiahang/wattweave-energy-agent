"""Plant registry: server-owned plant_id → (name, timezone) mapping."""

import pytest
from fastapi import HTTPException

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.plants import parse_plant_registry, resolve_plant

_REGISTRY = (
    '[{"plant_id": "plant_demo", "name": "示例家庭电站", '
    '"timezone": "Asia/Shanghai"}]'
)


def _settings(monkeypatch: pytest.MonkeyPatch, registry: str = _REGISTRY) -> Settings:
    monkeypatch.setenv("WATTWEAVE_AGENT_PLANT_REGISTRY", registry)
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_parse_registry() -> None:
    plants = parse_plant_registry(_REGISTRY)
    assert len(plants) == 1
    assert plants[0].plant_id == "plant_demo"
    assert plants[0].timezone == "Asia/Shanghai"


def test_parse_registry_rejects_invalid_json() -> None:
    with pytest.raises(RuntimeError, match="WATTWEAVE_AGENT_PLANT_REGISTRY"):
        parse_plant_registry("not-json")


def test_resolve_plant_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    plant = resolve_plant(_settings(monkeypatch), "plant_demo")
    assert plant.name == "示例家庭电站"


def test_resolve_plant_unknown_raises_404(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(HTTPException) as excinfo:
        resolve_plant(_settings(monkeypatch), "nope")
    assert excinfo.value.status_code == 404
