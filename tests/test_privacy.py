"""European structured PII must be masked without hiding energy readings."""

import pytest

from wattweave_energy_agent.privacy import sanitize_output, sanitize_text


def test_german_and_dutch_contacts_and_iban_are_redacted() -> None:
    text = (
        "Mail anna@example.de, Telefon +49 1512 3456789, "
        "NL 06 12345678, France +33 6 12 34 56 78, "
        "DE89370400440532013000, NL91ABNA0417164300"
    )
    safe = sanitize_text(text)
    assert "anna@example.de" not in safe
    assert "+49 1512 3456789" not in safe
    assert "06 12345678" not in safe
    assert "+33 6 12 34 56 78" not in safe
    assert "DE89370400440532013000" not in safe
    assert "NL91ABNA0417164300" not in safe


def test_energy_numbers_survive_and_luhn_card_is_redacted() -> None:
    safe = sanitize_text("12.3 kWh, 2026-09-30, card 4111 1111 1111 1111")
    assert "12.3 kWh" in safe
    assert "2026-09-30" in safe
    assert "4111 1111 1111 1111" not in safe


def test_secrets_are_rejected_on_input_and_redacted_on_output() -> None:
    token = "Bearer abcdefghijklmnopqrstuvwxyz123456"  # noqa: S105 - fixture
    with pytest.raises(ValueError, match="SECRET_DETECTED"):
        sanitize_text(token)
    assert token not in sanitize_output(token)
