"""Application factory."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import NotFound, install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import AdmissionMiddleware, BodySizeLimitMiddleware, RequestContextMiddleware
from app.database.session import get_db

VERSION = "1.0.0"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    docs = settings.environment != "production"
    app = FastAPI(
        title="Mostra em Descoberta API",
        version=VERSION,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    app.state.settings = settings
    install_error_handlers(app)

    # Order: last added runs first.
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
        )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list)
    app.add_middleware(AdmissionMiddleware, max_inflight=settings.db_pool_size)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RequestContextMiddleware, hsts=settings.cookie_secure)

    api = APIRouter(prefix="/api/v1")

    @api.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        """Liveness: the process answers."""
        return {"status": "ok", "version": VERSION}

    @api.get("/ready", tags=["ops"])
    def ready(db: Session = Depends(get_db)) -> JSONResponse:
        """Readiness: the database answers."""
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    from app.api import register_routers

    register_routers(api)
    app.include_router(api)
    if settings.static_dir:
        install_spa(app, Path(settings.static_dir))
    return app


def install_spa(app: FastAPI, root: Path) -> None:
    """Serves the built SPA: hashed assets are immutable, other files revalidate, unknown paths get index.html."""
    root = root.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"MD_STATIC_DIR has no index.html: {root}")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise NotFound("not_found", "Recurso não encontrado.")
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        if path.startswith("assets/") or "." in path.rsplit("/", 1)[-1]:
            raise NotFound("not_found", "Arquivo não encontrado.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
