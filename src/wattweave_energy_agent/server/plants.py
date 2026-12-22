"""Server-owned Plant registry — the trust anchor for plant_id → timezone.

The browser only ever references a plant_id served from here; the timezone
mapping never crosses the network boundary (spec §4.5). Source: the
``WATTWEAVE_AGENT_PLANT_REGISTRY`` JSON array in Settings.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException

from wattweave_energy_agent.config import Settings


@dataclass(frozen=True)
class PlantInfo:
    plant_id: str
    name: str
    timezone: str


def parse_plant_registry(raw: str) -> tuple[PlantInfo, ...]:
    """Parse the registry JSON; fail fast on malformed configuration."""
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid WATTWEAVE_AGENT_PLANT_REGISTRY JSON: {exc}") from exc
    if not isinstance(items, list) or not items:
        raise RuntimeError("WATTWEAVE_AGENT_PLANT_REGISTRY must be a non-empty JSON array")
    return tuple(
        PlantInfo(
            plant_id=item["plant_id"],
            name=item["name"],
            timezone=item["timezone"],
        )
        for item in items
    )


def resolve_plant(settings: Settings, plant_id: str) -> PlantInfo:
    for plant in parse_plant_registry(settings.plant_registry_raw):
        if plant.plant_id == plant_id:
            return plant
    raise HTTPException(status_code=404, detail="unknown plant")


def plants_router(settings: Settings) -> APIRouter:
    registry = parse_plant_registry(settings.plant_registry_raw)
    router = APIRouter()

    @router.get("/plants")
    def list_plants() -> list[dict[str, str]]:
        return [
            {"plantId": p.plant_id, "name": p.name, "timezone": p.timezone}
            for p in registry
        ]

    return router
