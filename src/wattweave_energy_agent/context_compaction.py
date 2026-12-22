"""Dedicated summary instructions; independent of the conversational System Prompt."""

import re
from pathlib import Path
from string import Formatter


def load_summary_prompt(path: Path) -> str:
    """Load a versioned template and fail before serving on invalid instructions."""
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"Summary prompt cannot be read: {path}") from exc
    content = re.sub(
        r"\A# WattWeave Energy Agent Summary Prompt\s*\nVersion: [^\n]+\s*\n",
        "",
        content,
        count=1,
    ).strip()
    if not content:
        raise RuntimeError(f"Summary prompt is empty: {path}")
    try:
        fields = [
            (name, spec, conversion)
            for _, name, spec, conversion in Formatter().parse(content)
            if name is not None
        ]
    except ValueError as exc:
        raise RuntimeError(f"Invalid summary prompt template: {path}") from exc
    if fields != [("messages", "", None)] or "\n<messages>\n{messages}\n</messages>" not in content:
        raise RuntimeError(f"Summary prompt must contain one plain messages block: {path}")
    return content
