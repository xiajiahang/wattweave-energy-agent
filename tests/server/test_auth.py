"""Stub auth: the static dev token maps to the configured dev user.

Settings fields carry ``validation_alias`` so constructor kwargs use the
env names (pydantic-settings semantics); tests set them via monkeypatch.
"""

import pytest
from fastapi import HTTPException

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.server.auth import Principal, principal_from_token


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    defaults = {
        "WATTWEAVE_AGENT_DEV_AUTH_TOKEN": "t1",
        "WATTWEAVE_AGENT_DEV_USER_ID": "u1",
    }
    for key, value in {**defaults, **env}.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_valid_token_returns_principal(monkeypatch: pytest.MonkeyPatch) -> None:
    principal = principal_from_token("t1", _settings(monkeypatch))
    assert principal == Principal(user_id="u1")


def test_wrong_token_raises_401(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(HTTPException) as excinfo:
        principal_from_token("wrong", _settings(monkeypatch))
    assert excinfo.value.status_code == 401


def test_empty_token_raises_401(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(HTTPException) as excinfo:
        principal_from_token("", _settings(monkeypatch))
    assert excinfo.value.status_code == 401
