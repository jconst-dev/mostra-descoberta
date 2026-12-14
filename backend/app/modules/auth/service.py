"""Sessions, login, logout and user administration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import AppError, Conflict, NotFound, Unauthorized
from app.core.security import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    needs_rehash,
    new_token,
    sha256,
    verify_password,
)
from app.database.models import AuthSession, EventMembership, Passport, Project, Role, SessionKind, User
from app.modules import audit
from app.modules.auth.principal import Principal


@dataclass
class IssuedSession:
    token: str
    csrf_token: str
    session: AuthSession


def _now() -> datetime:
    return datetime.now(UTC)


def create_session(
    db: Session,
    kind: SessionKind,
    ttl: timedelta,
    *,
    user: User | None = None,
    passport: Passport | None = None,
    project: Project | None = None,
) -> IssuedSession:
    token, csrf = new_token(), new_token()
    s = AuthSession(
        token_hash=sha256(token),
        csrf_hash=sha256(csrf),
        kind=kind,
        user_id=user.id if user else None,
        passport_id=passport.id if passport else None,
        project_id=project.id if project else None,
        expires_at=_now() + ttl,
    )
    db.add(s)
    db.flush()
    return IssuedSession(token, csrf, s)


def revoke_session(db: Session, session: AuthSession) -> None:
    if session.revoked_at is None:
        session.revoked_at = _now()


def revoke_sessions(
    db: Session, *, user_id: int | None = None, passport_id: int | None = None, project_id: int | None = None
) -> None:
    cond = (
        AuthSession.user_id == user_id
        if user_id is not None
        else AuthSession.passport_id == passport_id
        if passport_id is not None
        else AuthSession.project_id == project_id
    )
    db.execute(update(AuthSession).where(cond, AuthSession.revoked_at.is_(None)).values(revoked_at=_now()))


def load_principal(db: Session, token: str) -> Principal | None:
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == sha256(token)))
    if s is None or s.revoked_at is not None or s.expires_at <= _now():
        return None
    if s.kind is SessionKind.USER:
        user = db.get(User, s.user_id)
        if user is None or not user.is_active:
            return None
        p = Principal(kind=s.kind, session=s, user=user)
        for m in db.scalars(select(EventMembership).where(EventMembership.user_id == user.id)):
            p.roles.setdefault(m.event_id, set()).add(m.role)
            if m.role is Role.TEAM and m.project_id is not None:
                p.team_projects.setdefault(m.event_id, set()).add(m.project_id)
        return p
    if s.kind is SessionKind.VISITOR:
        passport = db.get(Passport, s.passport_id)
        if passport is None or passport.revoked_at is not None:
            return None
        return Principal(kind=s.kind, session=s, passport=passport)
    project = db.get(Project, s.project_id)
    if project is None or not project.is_active:
        return None
    return Principal(kind=s.kind, session=s, project=project)


def login(db: Session, settings: Settings, email: str, password: str, client_ip: str) -> tuple[User, IssuedSession]:
    email = email.strip().lower()
    window = settings.login_rate_window_seconds
    # Per account+IP and per IP (wider budget), so one IP cannot sweep many accounts.
    ratelimit.hit(f"login:{client_ip}:{email}", settings.login_rate_limit, window)
    ratelimit.hit(f"login-ip:{client_ip}", settings.login_rate_limit * 5, window)
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(user.password_hash if user else None, password) or user is None or not user.is_active:
        raise Unauthorized("invalid_credentials", "E-mail ou senha incorretos.")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = _now()
    issued = create_session(db, SessionKind.USER, timedelta(minutes=settings.session_ttl_minutes), user=user)
    ratelimit.reset(f"login:{client_ip}:{email}")
    audit.record(db, Principal(kind=SessionKind.USER, session=issued.session, user=user), "auth.login", "user", user.id)
    return user, issued


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError("weak_password", f"A senha deve ter pelo menos {MIN_PASSWORD_LENGTH} caracteres.")
    if len(password) > 256:
        raise AppError("weak_password", "A senha é longa demais.")


def create_user(
    db: Session,
    email: str,
    display_name: str,
    password: str,
    *,
    superadmin: bool = False,
    actor: Principal | None = None,
) -> User:
    validate_password(password)
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("email_taken", "Já existe um usuário com este e-mail.")
    user = User(
        email=email, display_name=display_name.strip(), password_hash=hash_password(password), is_superadmin=superadmin
    )
    db.add(user)
    db.flush()
    audit.record(db, actor, "user.create", "user", user.id, superadmin=superadmin)
    return user


def change_password(db: Session, principal: Principal, current: str, new: str) -> None:
    user = principal.user
    assert user is not None
    if not verify_password(user.password_hash, current):
        raise Unauthorized("invalid_credentials", "Senha atual incorreta.")
    validate_password(new)
    user.password_hash = hash_password(new)
    # Every other session of this user is revoked; the current one stays.
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.id != principal.session.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    audit.record(db, principal, "user.password_change", "user", user.id)


def set_user_active(db: Session, actor: Principal, user_id: int, active: bool) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("user_not_found", "Usuário não encontrado.")
    user.is_active = active
    if not active:
        revoke_sessions(db, user_id=user.id)
    audit.record(db, actor, "user.activate" if active else "user.deactivate", "user", user.id)
    return user
