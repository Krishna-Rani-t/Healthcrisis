"""FastAPI application factory.

Run locally:   uvicorn app.main:app --reload --port 8000
On Cloud Run:  see ../Dockerfile (serves the built React UI from the same origin).
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.routes import router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.middleware import AccessLogMiddleware, BodySizeLimitMiddleware, SecurityHeadersMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.engine.common import InvalidActionError, UnknownEntityError
from app.engine.pipeline import SupplyIntelligenceEngine
from app.services.copilot import CopilotService

logger = logging.getLogger("medsupply")


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(UnknownEntityError)
    async def _not_found(_: Request, exc: UnknownEntityError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(InvalidActionError)
    async def _bad_action(_: Request, exc: InvalidActionError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Echo field locations and messages only - never the raw (possibly hostile) input.
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"path": request.url.path})
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built single-page app (same origin => no CORS needed in production)."""
    index_file = dist / "index.html"
    if not index_file.is_file():
        logger.info("frontend_dist_missing", extra={"path": str(dist)})
        return
    root = dist.resolve()
    assets = root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")
    index_html = index_file.read_bytes()

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def spa(full_path: str) -> Response:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():  # blocks path traversal
                return FileResponse(candidate)
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a fully configured application instance."""
    settings = settings or get_settings()
    configure_logging()

    app = FastAPI(
        title="MedSupply AI - Last-Mile Medicine Supply Intelligence",
        description=(
            "Predictive stockout detection, FEFO expiry intelligence, constrained inter-facility "
            "redistribution, net-aware procurement planning and a Gemini decision copilot."
        ),
        version=__version__,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.settings = settings
    app.state.engine = SupplyIntelligenceEngine()
    app.state.copilot = CopilotService(settings)
    app.include_router(router)
    _register_exception_handlers(app)

    # Starlette wraps in reverse order: the last middleware added is the outermost.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        RateLimitMiddleware,
        general_per_minute=settings.rate_limit_per_minute,
        copilot_per_minute=settings.copilot_rate_limit_per_minute,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key"],
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(SecurityHeadersMiddleware, production=settings.is_production)
    app.add_middleware(AccessLogMiddleware, google_cloud_project=settings.google_cloud_project)

    _mount_frontend(app, settings.frontend_dist)
    logger.info(
        "app_started",
        extra={"version": __version__, "env": settings.environment, "copilot": app.state.copilot.backend},
    )
    return app


app = create_app()
