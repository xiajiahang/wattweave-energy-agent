"""LangGraph Server protocol SSE event encoding (subset, spec §4.2).

Wire format per event::

    event: <name>\\n
    data: <json>\\n
    \\n

Event names emitted by this server: ``metadata``, ``messages``,
``values``, ``error``, ``end`` — the public stream contract consumed by
``useStream``. Token chunks carry a ``[message_dict, metadata_dict]``
tuple, the legacy shape the SDK's react hook actually parses.
"""

from __future__ import annotations

import json
from typing import Any


def encode_event(event: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"
