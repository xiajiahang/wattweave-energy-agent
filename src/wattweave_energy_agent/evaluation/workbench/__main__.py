"""Start the local expert UI against explicit Suite artifact/config locations."""

import argparse
from pathlib import Path

import uvicorn

from wattweave_energy_agent.evaluation.workbench.api import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="WATTWEAVE Eval Workbench (local, no model calls)")
    parser.add_argument("--runs-root", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--config", action="append", type=Path, default=[])
    parser.add_argument("--frontend-dist", type=Path, default=Path("frontend/dist"))
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    if not (args.frontend_dist / "workbench.html").is_file():
        parser.error("Build frontend first: cd frontend && npm run build")
    uvicorn.run(
        create_app(args.runs_root, args.state_root, args.config, frontend_dist=args.frontend_dist),
        host="127.0.0.1",
        port=args.port,
    )


if __name__ == "__main__":
    main()
