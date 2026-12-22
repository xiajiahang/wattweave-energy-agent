"""Stub dev authentication — the single replacement point for the gateway.

V1 standalone frontend: one static bearer token (``Settings.dev_auth_token``)
maps to the configured dev ``user_id``. When the WATTWEAVE gateway takes over,
only this module changes; the rest of the server consumes ``Principal``
and never sees tokens (spec §4.5, Decision D4).
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from wattweave_energy_agent.config import Settings


@dataclass(frozen=True)
class Principal:
    """Server-resolved identity. Never derived from browser-supplied fields."""

    user_id: str


def principal_from_token(token: str, settings: Settings) -> Principal:
    if not token or token != settings.dev_auth_token:
        raise HTTPException(status_code=401, detail="unauthorized")
    return Principal(user_id=settings.dev_user_id)
