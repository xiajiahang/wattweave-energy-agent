"""Loopback-only HTTP boundary; no Agent execution or Judge operations."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from wattweave_energy_agent.evaluation.workbench.catalog import Catalog
from wattweave_energy_agent.evaluation.workbench.models import (
    MappingRequest,
    ReviewRequest,
    RevisionRequest,
)
from wattweave_energy_agent.evaluation.workbench.store import CATEGORIES, Store


def create_app(
    runs_root: Path, state_root: Path, configs: list[Path], *, frontend_dist: Path | None = None
) -> FastAPI:
    catalog, store = Catalog(runs_root), Store(state_root, configs)
    app = FastAPI(title="WATTWEAVE Eval Workbench", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    token = secrets.token_urlsafe(32)
    prefix = "/workbench-api"

    @app.middleware("http")
    async def local_boundary(request: Request, call_next: Any) -> Any:
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            local_origin = not origin or urlsplit(origin).hostname in {"localhost", "127.0.0.1"}
            if not local_origin or not secrets.compare_digest(
                request.headers.get("x-workbench-token", ""), token
            ):
                return JSONResponse({"detail": "Local Workbench session token required"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(ValueError)
    async def invalid(_request: Request, error: ValueError) -> JSONResponse:
        status = 409 if "changed" in str(error) else 422
        return JSONResponse({"detail": str(error)}, status)

    @app.exception_handler(OSError)
    async def missing(_request: Request, error: OSError) -> JSONResponse:
        return JSONResponse({"detail": f"Artifact unavailable: {error}"}, 422)

    @app.get(prefix + "/session")
    def session() -> dict[str, Any]:
        return {
            "token": token,
            "schemaVersion": "1.0.0",
            "categories": CATEGORIES,
            "runsRoot": str(catalog.root),
            "stateRoot": str(store.root),
        }

    @app.get(prefix + "/runs")
    def runs() -> list[dict[str, Any]]:
        return catalog.runs()

    @app.get(prefix + "/runs/{run_id}")
    def run_detail(run_id: str, grading_id: str | None = None) -> dict[str, Any]:
        return store.enrich(catalog.detail(run_id, grading_id), catalog)

    @app.get(prefix + "/runs/{run_id}/trials/{case_id}/{trial_id}")
    def trial(
        run_id: str, case_id: str, trial_id: str, grading_id: str | None = None
    ) -> dict[str, Any]:
        return catalog.trial(run_id, case_id, trial_id, grading_id)

    @app.get(prefix + "/artifacts/{identifier}")
    def artifact(
        identifier: str, ref: str, case_id: str | None = None, trial_id: str | None = None
    ) -> dict[str, str]:
        return catalog.artifact(identifier, ref, case_id=case_id, trial_id=trial_id)

    @app.post(prefix + "/runs/{run_id}/mapping")
    def mapping(run_id: str, body: MappingRequest) -> dict[str, Any]:
        detail = catalog.detail(run_id)
        case = next((c for c in detail["cases"] if c["caseId"] == body.case_id), None)
        if not case:
            raise ValueError("Unknown frozen case")
        return store.save_metadata(
            case["standardKey"], case["case"], dict(body.mapping), version=body.version
        )

    @app.post(prefix + "/runs/{run_id}/gradings/{grading_id}/reviews")
    def review(run_id: str, grading_id: str, body: ReviewRequest) -> dict[str, Any]:
        return store.save_review(catalog, run_id, grading_id, body.wire())

    @app.get(prefix + "/sources")
    def sources() -> list[dict[str, Any]]:
        return store.sources()

    @app.get(prefix + "/sources/{identifier}/{case_id}")
    def source(identifier: str, case_id: str) -> dict[str, Any]:
        return store.source(identifier, case_id)

    @app.post(prefix + "/sources/{identifier}/{case_id}/revisions")
    def revision(identifier: str, case_id: str, body: RevisionRequest) -> dict[str, Any]:
        return store.save_revision(identifier, case_id, body.wire())

    if frontend_dist and (frontend_dist / "workbench.html").is_file():
        app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(frontend_dist / "workbench.html")

    return app
