"""Hermetic Workbench browser fixture: scripted Suite graph, no supplier calls."""

from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from wattweave_energy_agent.evaluation.suite.assets import load_config, write_json
from wattweave_energy_agent.evaluation.suite.execution import run_suite
from wattweave_energy_agent.evaluation.suite.grading import grade_run
from wattweave_energy_agent.evaluation.suite.regression import build_report, save_report
from wattweave_energy_agent.evaluation.workbench.api import create_app

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    with TemporaryDirectory(prefix="wattweave-workbench-e2e-") as temporary:
        root = Path(temporary).resolve()
        cfg = load_config(ROOT / "evals/home-energy-plant/suite/examples/engineering.config.json")
        cfg.repetitions = {"reserve-conversation": 1}
        cfg.concurrency = 1
        write_json(root / "config.json", cfg.wire())
        run, grading = root / "runs/run", root / "runs/grading"
        result = run_suite(cfg, run)
        if any(trial["observation"] != "COMPLETE" for trial in result["trials"]):
            raise RuntimeError("Scripted Workbench fixture failed; run from the repository root")
        grade_run(run, grading)
        save_report(build_report(run, grading), root / "runs/report")
        uvicorn.run(
            create_app(
                root / "runs",
                root / "state",
                [root / "config.json"],
                frontend_dist=ROOT / "frontend/dist",
            ),
            host="127.0.0.1",
            port=8012,
        )


if __name__ == "__main__":
    main()
