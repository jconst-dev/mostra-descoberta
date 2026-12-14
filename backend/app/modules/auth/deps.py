"""Request dependencies: session cookie, CSRF and origin checks."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, Unauthorized
from app.core.security import constant_time_equals, sha256
from app.database.models import SessionKind
from app.database.session import get_db
from app.modules.auth.principal import Principal
from app.modules.auth.service import IssuedSession, load_principal

SESSION_COOKIE = "md_session"
CSRF_COOKIE = "md_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def settings_dep(request: Request) -> Settings:
    """Settings of the running app (``create_app`` stores them in ``app.state``)."""
    return getattr(request.app.state, "settings", None) or get_settings()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def set_session_cookies(response: Response, issued: IssuedSession, settings: Settings) -> None:
    max_age = int((issued.session.expires_at - issued.session.created_at).total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        issued.token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    # Readable by the page's JS (double-submit); useless without the HttpOnly session cookie.
    response.set_cookie(
        CSRF_COOKIE,
        issued.csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(
            name, path="/", secure=settings.cookie_secure, httponly=name == SESSION_COOKIE, samesite="lax"
        )


def check_origin(request: Request, settings: Settings = Depends(settings_dep)) -> None:
    """Unsafe methods must come from our own origin (or a configured CORS origin)."""
    if request.method in SAFE_METHODS:
        return
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return  # non-browser clients; CSRF token still required for authenticated mutations
    parts = urlsplit(origin)
    host = parts.hostname or ""
    own = f"{parts.scheme}://{parts.netloc}"
    if host in settings.allowed_host_list or own in settings.cors_origin_list:
        return
    raise Forbidden("bad_origin", "Origem da requisição não permitida.")


def optional_principal(request: Request, db: Session = Depends(get_db)) -> Principal | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    principal = load_principal(db, token)
    if principal and request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not constant_time_equals(sha256(sent), principal.session.csrf_hash):
            raise Forbidden("csrf_failed", "Sessão expirada ou inválida. Recarregue a página.")
    return principal


def current_principal(principal: Principal | None = Depends(optional_principal)) -> Principal:
    if principal is None:
        raise Unauthorized("not_authenticated", "Faça login para continuar.")
    return principal


def current_user(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind is not SessionKind.USER:
        raise Unauthorized("not_authenticated", "Faça login com sua conta da organização.")
    return principal


def current_visitor(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind is not SessionKind.VISITOR:
        raise Unauthorized("no_passport", "Ative seu passaporte para continuar.")
    return principal


def current_team(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind is not SessionKind.TEAM:
        raise Unauthorized("no_team_access", "Use o link de acesso da equipe.")
    return principal


def superadmin(principal: Principal = Depends(current_user)) -> Principal:
    if not principal.is_superadmin:
        raise Forbidden("forbidden", "Somente administradores da plataforma.")
    return principal
