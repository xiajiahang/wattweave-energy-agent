"""Create a dedicated local simulation DB/role; never alter existing app credentials."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

CONNECTION = Path.home() / ".local/state/wattweave-user-simulation/six-month-v1/connection.json"
DOCKER = shutil.which("docker") or "docker"
CONTAINER = "wattweave-energy-agent-postgres-1"


def main():
    if CONNECTION.exists():
        print("Connection file already exists; preserving credentials.")
        return
    result = subprocess.run(  # noqa: S603 -- fixed local Docker container, no shell
        [DOCKER, "inspect", CONTAINER], check=True, capture_output=True, text=True
    )
    env = dict(v.split("=", 1) for v in json.loads(result.stdout)[0]["Config"]["Env"] if "=" in v)
    owner = env["POSTGRES_USER"]
    suffix = secrets.token_hex(4)
    role = "wattweave_sim_" + suffix
    database = "wattweave_simulation_" + suffix
    password = secrets.token_hex(24)
    # Identifiers/password contain only fixed alphabetic prefixes and random hex.
    statement = (
        f"CREATE ROLE {role} LOGIN PASSWORD '{password}';\n"
        f"CREATE DATABASE {database} OWNER {role};\n"
    )
    try:
        subprocess.run(  # noqa: S603 -- generated hex SQL passed on stdin, no shell
            [
                DOCKER,
                "exec",
                "-i",
                CONTAINER,
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                owner,
                "-d",
                "postgres",
            ],
            input=statement,
            text=True,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError:
        raise RuntimeError(
            "Unable to prepare isolated simulation database; no credentials printed"
        ) from None
    connection = dict(
        base_url="http://127.0.0.1:18000",
        token=secrets.token_urlsafe(32),
        plant_id="plant-user-simulation-six-month-v1",
        user_id="user-simulation-six-month-v1",
        campaign="six-month-v1",
        database_url=f"postgresql://{role}:{password}@127.0.0.1:5432/{database}",
    )
    CONNECTION.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(CONNECTION, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(connection, f)
    print("Dedicated local PostgreSQL role/database and private connection file created.")


if __name__ == "__main__":
    main()
