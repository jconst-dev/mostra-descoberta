"""Auth endpoints: staff login/logout, current principal, users."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.models import EventMembership, User
from app.database.session import get_db
from app.modules.auth import service
from app.modules.auth.deps import (
    clear_session_cookies,
    client_ip,
    current_principal,
    current_user,
    optional_principal,
    set_session_cookies,
    settings_dep,
    superadmin,
)
from app.modules.auth.principal import Principal

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class MembershipOut(BaseModel):
    event_id: int
    role: str
    project_id: int | None


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str
    is_superadmin: bool
    is_active: bool


class MeOut(BaseModel):
    kind: str
    user: UserOut | None = None
    memberships: list[MembershipOut] = []
    passport_event_id: int | None = None
    project_id: int | None = None
    event_id: int | None = None


def user_out(u: User) -> UserOut:
    return UserOut(
        id=u.id, email=u.email, display_name=u.display_name, is_superadmin=u.is_superadmin, is_active=u.is_active
    )


@router.post("/login", response_model=MeOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    previous: Principal | None = Depends(optional_principal),
) -> MeOut:
    if previous is not None:  # session rotation: the old session never survives a login
        service.revoke_session(db, previous.session)
    user, issued = service.login(db, settings, body.email, body.password, client_ip(request))
    db.commit()
    set_session_cookies(response, issued, settings)
    return _me_for_user(db, user)


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    principal: Principal | None = Depends(optional_principal),
) -> Response:
    if principal is not None:
        service.revoke_session(db, principal.session)
        db.commit()
    clear_session_cookies(response, settings)
    response.status_code = 204
    return response


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> MeOut:
    if principal.user:
        return _me_for_user(db, principal.user)
    if principal.passport:
        return MeOut(
            kind="visitor", event_id=principal.passport.event_id, passport_event_id=principal.passport.event_id
        )
    assert principal.project
    return MeOut(kind="team", project_id=principal.project.id, event_id=principal.project.event_id)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChangeIn, db: Session = Depends(get_db), principal: Principal = Depends(current_user)
) -> Response:
    service.change_password(db, principal, body.current_password, body.new_password)
    db.commit()
    return Response(status_code=204)


def _me_for_user(db: Session, user: User) -> MeOut:
    ms = db.scalars(select(EventMembership).where(EventMembership.user_id == user.id)).all()
    return MeOut(
        kind="user",
        user=user_out(user),
        memberships=[MembershipOut(event_id=m.event_id, role=m.role.value, project_id=m.project_id) for m in ms],
    )


# ----------------------------------------------------------------------------- platform users
class UserCreateIn(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=256)
    is_superadmin: bool = False


@users_router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: Principal = Depends(superadmin)) -> list[UserOut]:
    return [user_out(u) for u in db.scalars(select(User).order_by(User.email))]


@users_router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserCreateIn, db: Session = Depends(get_db), actor: Principal = Depends(superadmin)) -> UserOut:
    user = service.create_user(
        db, str(body.email), body.display_name, body.password, superadmin=body.is_superadmin, actor=actor
    )
    db.commit()
    return user_out(user)


class UserActiveIn(BaseModel):
    is_active: bool


@users_router.patch("/{user_id}", response_model=UserOut)
def set_active(
    user_id: int, body: UserActiveIn, db: Session = Depends(get_db), actor: Principal = Depends(superadmin)
) -> UserOut:
    user = service.set_user_active(db, actor, user_id, body.is_active)
    db.commit()
    return user_out(user)
