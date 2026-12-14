"""Persistence model. All timestamps are timezone-aware UTC.

Same-event integrity is enforced by the database through composite foreign keys
(``(event_id, x_id) -> x(event_id, id)``), not only by service filters.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map: ClassVar[dict[Any, Any]] = {datetime: DateTime(timezone=True)}


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    return Enum(
        cls,
        name=name,
        values_callable=lambda e: [m.value for m in e],
        native_enum=False,
        length=20,
        validate_strings=True,
    )


class EventStatus(enum.StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"
    ARCHIVED = "archived"


class Role(enum.StrEnum):
    ORGANIZER = "organizer"  # full event management
    ATTENDANT = "attendant"  # passport delivery, bus calls read-only
    JUDGE = "judge"  # jury evaluation (reserved; visitor ranking is separate)
    TEAM = "team"  # own project results only


class PassportStatus(enum.StrEnum):
    ISSUED = "issued"
    DELIVERED = "delivered"
    ACTIVATED = "activated"
    REVOKED = "revoked"


class SessionKind(enum.StrEnum):
    USER = "user"
    VISITOR = "visitor"
    TEAM = "team"


class BadgeRule(enum.StrEnum):
    EVALUATED_COUNT = "evaluated_count"  # threshold = number of distinct projects
    DISTINCT_COURSES = "distinct_courses"  # threshold = number of distinct courses
    COMPLETE_COURSE = "complete_course"  # threshold = minimum projects in the course
    PIONEER = "pioneer"  # threshold = first N passports to reach the challenge goal
    ALL_PROJECTS = "all_projects"  # threshold unused


class Audience(enum.StrEnum):
    ALL = "all"
    VISITORS = "visitors"
    STAFF = "staff"
    TEAMS = "teams"
    SCHOOL = "school"  # visitors of school_id (and class_id if set)


# ----------------------------------------------------------------------------- identity
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_superadmin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_login_at: Mapped[datetime | None]


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    status: Mapped[EventStatus] = mapped_column(_enum(EventStatus, "event_status"), default=EventStatus.DRAFT)
    timezone: Mapped[str] = mapped_column(String(64), default="America/Sao_Paulo")
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    challenge_goal: Mapped[int] = mapped_column(SmallInteger, default=3)
    completion_target_pct: Mapped[int] = mapped_column(SmallInteger, default=60)
    ranking_min_evaluations: Mapped[int] = mapped_column(Integer, default=10)
    ranking_min_score: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("4.50"))
    ranking_min_evaluations_for_score: Mapped[int] = mapped_column(Integer, default=4)
    ranking_policy: Mapped[str] = mapped_column(String(40), default="legacy-v1")
    results_published: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (
        CheckConstraint("challenge_goal >= 1", name="challenge_goal_positive"),
        CheckConstraint("completion_target_pct BETWEEN 0 AND 100", name="target_pct_range"),
        CheckConstraint("ranking_min_evaluations >= 1", name="rank_min_eval"),
        CheckConstraint("ranking_min_evaluations_for_score >= 1", name="rank_min_eval_score"),
        CheckConstraint("ranking_min_score BETWEEN 1 AND 5", name="rank_min_score"),
    )


class EventMembership(Base):
    __tablename__ = "event_memberships"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[Role] = mapped_column(_enum(Role, "member_role"))
    project_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (
        ForeignKeyConstraint(["event_id", "project_id"], ["projects.event_id", "projects.id"], ondelete="CASCADE"),
        CheckConstraint("(role = 'team') = (project_id IS NOT NULL)", name="team_has_project"),
        Index("uq_membership", "event_id", "user_id", "role", text("coalesce(project_id, 0)"), unique=True),
    )


class AuthSession(Base):
    """Opaque session; only the SHA-256 of the token and of the CSRF token are stored."""

    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    kind: Mapped[SessionKind] = mapped_column(_enum(SessionKind, "session_kind"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    passport_id: Mapped[int | None] = mapped_column(ForeignKey("passports.id", ondelete="CASCADE"))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    __table_args__ = (
        CheckConstraint(
            "(kind = 'user' AND user_id IS NOT NULL AND passport_id IS NULL AND project_id IS NULL) OR "
            "(kind = 'visitor' AND passport_id IS NOT NULL AND user_id IS NULL AND project_id IS NULL) OR "
            "(kind = 'team' AND project_id IS NOT NULL AND user_id IS NULL AND passport_id IS NULL)",
            name="subject_matches_kind",
        ),
        Index("ix_sessions_user", "user_id"),
        Index("ix_sessions_passport", "passport_id"),
        Index("ix_sessions_project", "project_id"),
    )


class RateLimitBucket(Base):
    """Fixed-window counters shared by all processes (login, token exchange)."""

    __tablename__ = "rate_limit_buckets"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    window_start: Mapped[datetime]
    count: Mapped[int] = mapped_column(Integer, default=0)


# ----------------------------------------------------------------------------- catalogue
class Course(Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    __table_args__ = (UniqueConstraint("event_id", "name"), UniqueConstraint("event_id", "id"))


class School(Base):
    __tablename__ = "schools"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    classes: Mapped[list[SchoolClass]] = relationship(back_populates="school", order_by="SchoolClass.name")
    __table_args__ = (UniqueConstraint("event_id", "name"), UniqueConstraint("event_id", "id"))


class SchoolClass(Base):
    __tablename__ = "school_classes"
    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    school: Mapped[School] = relationship(back_populates="classes")
    __table_args__ = (UniqueConstraint("school_id", "name"), UniqueConstraint("school_id", "id"))


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(20))  # public identifier, e.g. P01
    title: Mapped[str] = mapped_column(String(160))
    team_name: Mapped[str] = mapped_column(String(160), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    course_id: Mapped[int | None]
    # Stand token: printed on the poster, needed to reprint it, so stored as is (never logged).
    stand_token: Mapped[str] = mapped_column(String(16), unique=True)
    # Team access token: shown once on rotation, stored only as SHA-256.
    team_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    current_scheme_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluation_schemes.id", use_alter=True, name="fk_projects_current_scheme")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # archived projects keep their history
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (
        UniqueConstraint("event_id", "code"),
        UniqueConstraint("event_id", "id"),
        ForeignKeyConstraint(["event_id", "course_id"], ["courses.event_id", "courses.id"]),
    )


class EvaluationScheme(Base):
    """Immutable once evaluated: editing criteria of a used scheme creates a new version."""

    __tablename__ = "evaluation_schemes"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    scale_min: Mapped[int] = mapped_column(SmallInteger, default=1)
    scale_max: Mapped[int] = mapped_column(SmallInteger, default=5)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    criteria: Mapped[list[Criterion]] = relationship(order_by="Criterion.position", cascade="all, delete-orphan")
    __table_args__ = (
        UniqueConstraint("project_id", "version"),
        CheckConstraint("scale_min >= 0 AND scale_max > scale_min", name="scale_valid"),
    )


class Criterion(Base):
    __tablename__ = "criteria"
    id: Mapped[int] = mapped_column(primary_key=True)
    scheme_id: Mapped[int] = mapped_column(ForeignKey("evaluation_schemes.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(SmallInteger)
    label: Mapped[str] = mapped_column(String(160))
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.00"))
    __table_args__ = (
        UniqueConstraint("scheme_id", "position"),
        UniqueConstraint("scheme_id", "id"),
        CheckConstraint("weight > 0", name="weight_positive"),
    )


# ----------------------------------------------------------------------------- passports
class Passport(Base):
    __tablename__ = "passports"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    # Bearer credential printed on the card (never logged; exchanged for a session).
    code: Mapped[str] = mapped_column(String(20), unique=True)
    status: Mapped[PassportStatus] = mapped_column(
        _enum(PassportStatus, "passport_status"), default=PassportStatus.ISSUED
    )
    school_id: Mapped[int | None]
    class_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    delivered_at: Mapped[datetime | None]
    activated_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    challenge_completed_at: Mapped[datetime | None]
    __table_args__ = (
        UniqueConstraint("event_id", "id"),
        ForeignKeyConstraint(["event_id", "school_id"], ["schools.event_id", "schools.id"]),
        ForeignKeyConstraint(["school_id", "class_id"], ["school_classes.school_id", "school_classes.id"]),
        CheckConstraint("class_id IS NULL OR school_id IS NOT NULL", name="class_needs_school"),
        CheckConstraint(
            "(status = 'activated') = (activated_at IS NOT NULL AND revoked_at IS NULL) OR status = 'revoked'",
            name="activated_consistent",
        ),
        CheckConstraint("(status = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_consistent"),
        Index("ix_passports_event_status", "event_id", "status"),
        Index("ix_passports_school", "school_id", "class_id"),
    )


class PassportReservation(Base):
    """Delivery lock held by one staff session; persistent across restarts."""

    __tablename__ = "passport_reservations"
    passport_id: Mapped[int] = mapped_column(ForeignKey("passports.id", ondelete="CASCADE"), primary_key=True)
    holder_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    holder_session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


# ----------------------------------------------------------------------------- evaluations
class EvaluatorKind(enum.StrEnum):
    VISITOR = "visitor"  # passport holder; feeds badges and the visitor ranking
    JUDGE = "judge"  # jury member; kept apart, never mixed into the visitor ranking


class Evaluation(Base):
    __tablename__ = "evaluations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int]
    evaluator_kind: Mapped[EvaluatorKind] = mapped_column(
        _enum(EvaluatorKind, "evaluator_kind"), default=EvaluatorKind.VISITOR
    )
    passport_id: Mapped[int | None]
    judge_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    project_id: Mapped[int]
    scheme_id: Mapped[int] = mapped_column(ForeignKey("evaluation_schemes.id"))
    total: Mapped[int] = mapped_column(Integer)  # plain sum of scores (legacy "pontos")
    weighted_mean: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # sum(w*s)/sum(w), exact for unit weights
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    scores: Mapped[list[EvaluationScore]] = relationship(
        cascade="all, delete-orphan", order_by="EvaluationScore.position"
    )
    __table_args__ = (
        UniqueConstraint("passport_id", "project_id"),
        UniqueConstraint("judge_user_id", "project_id"),
        CheckConstraint(
            "(evaluator_kind = 'visitor' AND passport_id IS NOT NULL AND judge_user_id IS NULL) OR "
            "(evaluator_kind = 'judge' AND judge_user_id IS NOT NULL AND passport_id IS NULL)",
            name="evaluator_matches_kind",
        ),
        # Passports are never hard-deleted (revoked instead); CASCADE only serves event deletion.
        ForeignKeyConstraint(["event_id", "passport_id"], ["passports.event_id", "passports.id"], ondelete="CASCADE"),
        # NO ACTION: a project with evaluations cannot be deleted (it is archived instead).
        ForeignKeyConstraint(["event_id", "project_id"], ["projects.event_id", "projects.id"]),
        Index("ix_evaluations_event_created", "event_id", "created_at"),
        Index("ix_evaluations_project", "project_id"),
    )


class EvaluationScore(Base):
    __tablename__ = "evaluation_scores"
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), primary_key=True)
    criterion_id: Mapped[int] = mapped_column(ForeignKey("criteria.id"), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    score: Mapped[int] = mapped_column(SmallInteger)
    __table_args__ = (CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),)


# ----------------------------------------------------------------------------- gamification
class BadgeDefinition(Base):
    __tablename__ = "badge_definitions"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(40))
    icon: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(200))
    rule: Mapped[BadgeRule] = mapped_column(_enum(BadgeRule, "badge_rule"))
    threshold: Mapped[int] = mapped_column(Integer, default=1)
    is_main: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(SmallInteger)
    rule_version: Mapped[int] = mapped_column(SmallInteger, default=1)
    __table_args__ = (UniqueConstraint("event_id", "key"), CheckConstraint("threshold >= 1", name="threshold_pos"))


class BadgeAward(Base):
    """Permanent once granted (policy documented in docs/business-rules.md)."""

    __tablename__ = "badge_awards"
    passport_id: Mapped[int] = mapped_column(ForeignKey("passports.id", ondelete="CASCADE"), primary_key=True)
    badge_id: Mapped[int] = mapped_column(ForeignKey("badge_definitions.id", ondelete="CASCADE"), primary_key=True)
    awarded_at: Mapped[datetime] = mapped_column(default=utcnow)
    evaluation_id: Mapped[int | None] = mapped_column(ForeignKey("evaluations.id", ondelete="SET NULL"))


# ----------------------------------------------------------------------------- operations
class Alert(Base):
    """Bus call: pauses evaluations of visitors of a school (or one class) while active."""

    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    school_id: Mapped[int]
    class_id: Mapped[int | None]
    message: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    ended_at: Mapped[datetime | None]
    __table_args__ = (
        ForeignKeyConstraint(["event_id", "school_id"], ["schools.event_id", "schools.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["school_id", "class_id"], ["school_classes.school_id", "school_classes.id"], ondelete="CASCADE"
        ),
        Index("ix_alerts_active", "event_id", "school_id", postgresql_where=text("ended_at IS NULL")),
    )


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    audience: Mapped[Audience] = mapped_column(_enum(Audience, "audience"))
    school_id: Mapped[int | None]
    class_id: Mapped[int | None]
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime | None]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        ForeignKeyConstraint(["event_id", "school_id"], ["schools.event_id", "schools.id"], ondelete="CASCADE"),
        CheckConstraint("(audience = 'school') = (school_id IS NOT NULL)", name="school_audience"),
        Index("ix_notifications_event", "event_id", "created_at"),
    )


class NotificationRead(Base):
    __tablename__ = "notification_reads"
    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    passport_id: Mapped[int | None] = mapped_column(ForeignKey("passports.id", ondelete="CASCADE"))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    read_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (
        CheckConstraint("num_nonnulls(user_id, passport_id, project_id) = 1", name="one_reader"),
        Index(
            "uq_notification_reader",
            "notification_id",
            text("coalesce(user_id, 0)"),
            text("coalesce(passport_id, 0)"),
            text("coalesce(project_id, 0)"),
            unique=True,
        ),
    )


class RaffleDraw(Base):
    __tablename__ = "raffle_draws"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    prize: Mapped[str] = mapped_column(String(120))
    pickup: Mapped[str] = mapped_column(String(200))
    winner_passport_id: Mapped[int]
    eligible_count: Mapped[int] = mapped_column(Integer)
    eligible_snapshot: Mapped[list[int]] = mapped_column(JSON)  # passport ids that could win
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    claimed_at: Mapped[datetime | None]
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        ForeignKeyConstraint(["event_id", "winner_passport_id"], ["passports.event_id", "passports.id"]),
        UniqueConstraint("event_id", "winner_passport_id"),  # one prize per visitor (legacy policy)
    )


class AuditEntry(Base):
    __tablename__ = "audit_entries"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_kind: Mapped[str] = mapped_column(String(20))  # user | visitor | team | system
    action: Mapped[str] = mapped_column(String(60))
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[str | None] = mapped_column(String(60))
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (Index("ix_audit_event_created", "event_id", "created_at"),)


class FeedItem(Base):
    """Append-only per-event change feed; SSE clients resume from the last id."""

    __tablename__ = "feed_items"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(String(40))
    # Routing (who may receive it); payload never contains credentials.
    audience: Mapped[Audience] = mapped_column(_enum(Audience, "audience"))
    school_id: Mapped[int | None]
    class_id: Mapped[int | None]
    project_id: Mapped[int | None]
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (Index("ix_feed_event_id", "event_id", "id"),)
