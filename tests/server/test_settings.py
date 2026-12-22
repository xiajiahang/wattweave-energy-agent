"""Server settings: stub auth token, dev user, and the Plant registry JSON."""

from wattweave_energy_agent.config import Settings


def test_server_settings_defaults() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
    )
    assert settings.dev_auth_token
    assert settings.dev_user_id
    assert "plant_demo" in settings.plant_registry_raw
