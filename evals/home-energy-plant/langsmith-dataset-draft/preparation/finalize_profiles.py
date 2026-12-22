"""Check all six recovered data scenes before publishing the profile index."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROFILES = ("general", "no_charge", "grid_import", "schedule", "warning", "injection")


def main():
    profiles = {}
    for name in PROFILES:
        path = ROOT / "profiles" / name / "environment.json"
        env = json.loads(path.read_text())
        assert env["fixture_recipe_version"] in {2, 3}, name
        assert Path(env["database_path"]).exists(), name
        payload = gzip.decompress(Path(env["scenario_path"]).read_bytes())
        assert hashlib.sha256(payload).hexdigest() == env["scenario_sha256"], name
        raw = json.loads(payload)
        for family in ("history", "statistics"):
            encoded = json.dumps(
                (raw["given"][family] if family == "history" else raw["given"][family][0]),
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
            env[family + "_sha256"] = hashlib.sha256(encoded).hexdigest()
        path.write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n")
        profiles[name] = env
    assert len({env["history_sha256"] for env in profiles.values()}) == 1
    assert len({env["statistics_sha256"] for env in profiles.values()}) == 1
    (ROOT / "profiles.json").write_text(json.dumps(profiles, ensure_ascii=False, indent=2) + "\n")
    print("Six profile scenes share identical verified history and statistical sources")


if __name__ == "__main__":
    main()
