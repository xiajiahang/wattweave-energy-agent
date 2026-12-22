"""Show progress from persisted records without exposing credentials or rerunning tasks."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path.home() / ".local/share/wattweave-user-simulation/outcomes-20261019-v2"


def main():
    result = {
        "pipeline": json.loads((ROOT / "pipeline-status.json").read_text())
        if (ROOT / "pipeline-status.json").exists()
        else {"status": "not_started"},
        "stages": {},
    }
    for stage in ("smoke", "pilot", "full"):
        folder = ROOT / stage
        sessions = [json.loads(p.read_text()) for p in folder.glob("actors/*/session.json")]
        receipt = folder / "gate.json"
        metrics = folder / "collected/metrics.json"
        result["stages"][stage] = {
            "sessions": len(sessions),
            "statuses": dict(Counter(s["status"] for s in sessions)),
            "user_turns": sum(len(s["turns"]) for s in sessions),
            "gate": json.loads(receipt.read_text()) if receipt.exists() else None,
            "metrics": json.loads(metrics.read_text()) if metrics.exists() else None,
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
