"""Conservative PII detection for European household-energy conversations."""

from __future__ import annotations

import ipaddress
import re
from typing import TypedDict

import phonenumbers
from stdnum import iban

_EMAIL = re.compile(r"(?<![\w.])[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,}(?!\w)")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_IP_CANDIDATE = re.compile(r"(?<![\w:.])(?:[0-9a-fA-F:.]{3,})(?![\w:.])")
_SECRET = re.compile(
    r"(?i)\b(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9_]{20,}|"
    r"Bearer\s+[a-z0-9._~+/-]{20,}|"
    r"(?:api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*"
    r"[\"']?[a-z0-9._~+/-]{16,})"
)


class Match(TypedDict):
    type: str
    value: str
    start: int
    end: int


def _luhn(value: str) -> bool:
    digits = [int(char) for char in value if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _regex_matches(kind: str, pattern: re.Pattern[str], value: str) -> list[Match]:
    return [
        {"type": kind, "value": match.group(), "start": match.start(), "end": match.end()}
        for match in pattern.finditer(value)
    ]


def detect_secret(value: str) -> list[Match]:
    return _regex_matches("secret", _SECRET, value)


def detect_phone(value: str) -> list[Match]:
    found: dict[tuple[int, int], Match] = {}
    for region in ("DE", "NL"):
        for match in phonenumbers.PhoneNumberMatcher(value, region):
            if not phonenumbers.is_valid_number(match.number):
                continue
            raw = match.raw_string
            # National formats are interpreted only for our two launch regions.
            if not raw.lstrip().startswith("+") and (
                phonenumbers.region_code_for_number(match.number) not in {"DE", "NL"}
            ):
                continue
            found[(match.start, match.end)] = {
                "type": "phone", "value": raw, "start": match.start, "end": match.end,
            }
    return sorted(found.values(), key=lambda match: match["start"])


def detect_iban(value: str) -> list[Match]:
    return [
        match for match in _regex_matches("iban", _IBAN, value)
        if iban.is_valid(match["value"].replace(" ", ""))
    ]


def detect_card(value: str) -> list[Match]:
    return [
        match for match in _regex_matches("credit_card", _CARD, value)
        if _luhn(match["value"])
    ]


def detect_ip(value: str) -> list[Match]:
    found: list[Match] = []
    for match in _IP_CANDIDATE.finditer(value):
        try:
            ipaddress.ip_address(match.group())
        except ValueError:
            continue
        found.append({
            "type": "ip", "value": match.group(),
            "start": match.start(), "end": match.end(),
        })
    return found


def sanitize_text(value: str) -> str:
    """Redact before input is sent to a checkpoint, trace, model, or title call."""
    if detect_secret(value):
        raise ValueError("SECRET_DETECTED")
    matches = (
        _regex_matches("email", _EMAIL, value)
        + detect_iban(value) + detect_card(value) + detect_phone(value) + detect_ip(value)
    )
    replacements = {
        "email": "[EMAIL]", "iban": "[IBAN]", "credit_card": "[CARD]",
        "phone": "[PHONE]", "ip": "[IP]",
    }
    # Prefer the earliest and longest match when detectors overlap.
    chosen: list[Match] = []
    for match in sorted(matches, key=lambda item: (item["start"], -item["end"])):
        if chosen and match["start"] < chosen[-1]["end"]:
            continue
        chosen.append(match)
    for match in reversed(chosen):
        value = value[:match["start"]] + replacements[match["type"]] + value[match["end"]:]
    return value


def sanitize_output(value: str) -> str:
    """Redact credentials on output instead of rejecting an already-run answer."""
    for match in reversed(detect_secret(value)):
        value = value[:match["start"]] + "[SECRET]" + value[match["end"]:]
    return sanitize_text(value)


def sanitize_structure(value: object) -> object:
    """Apply output redaction to complete protocol values, including Tool data."""
    if isinstance(value, str):
        return sanitize_output(value)
    if isinstance(value, list):
        return [sanitize_structure(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_structure(item) for key, item in value.items()}
    return value
