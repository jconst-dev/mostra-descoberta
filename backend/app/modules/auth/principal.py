"""Who is calling: a staff user, a visitor (passport) or a team (project)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.errors import Forbidden
from app.database.models import AuthSession, Passport, Project, Role, SessionKind, User


@dataclass
class Principal:
    kind: SessionKind
    session: AuthSession
    user: User | None = None
    passport: Passport | None = None
    project: Project | None = None
    # event_id -> roles (and team project ids) for users
    roles: dict[int, set[Role]] = field(default_factory=dict)
    team_projects: dict[int, set[int]] = field(default_factory=dict)

    @property
    def is_superadmin(self) -> bool:
        return bool(self.user and self.user.is_superadmin)

    def has_role(self, event_id: int, *roles: Role) -> bool:
        if self.kind is not SessionKind.USER:
            return False
        if self.is_superadmin:
            return True
        return bool(self.roles.get(event_id, set()) & set(roles))

    def require_role(self, event_id: int, *roles: Role) -> None:
        if not self.has_role(event_id, *roles):
            raise Forbidden("forbidden", "Você não tem permissão para esta ação neste evento.")

    def can_see_project_results(self, event_id: int, project_id: int) -> bool:
        if self.kind is SessionKind.TEAM:
            return self.project is not None and self.project.id == project_id
        if self.has_role(event_id, Role.ORGANIZER):
            return True
        return project_id in self.team_projects.get(event_id, set())


# Permission matrix (documented in docs/security.md). Superadmin passes every check.
STAFF = (Role.ORGANIZER, Role.ATTENDANT)
ORGANIZER = (Role.ORGANIZER,)
JUDGE = (Role.JUDGE,)
