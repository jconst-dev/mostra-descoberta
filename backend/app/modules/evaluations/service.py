"""Evaluation submission (visitor and jury) and per-project result aggregation.

Concurrency contract of ``submit_visitor``:
* the event row is read ``FOR SHARE``: closing the event (``FOR UPDATE``) waits for in-flight
  evaluations, and evaluations that start after the close see ``closed`` and are refused;
* the passport row is locked ``FOR UPDATE``: submissions of one passport are serialized, so the
  unique (passport, project) pair and the badge computation never race;
* a bus-call alert is honoured if it was committed before the evaluation reads alerts; an
  evaluation that committed first stays valid (documented in docs/business-rules.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.security import normalize_code
from app.database.models import (
    Alert,
    BadgeDefinition,
    Criterion,
    Evaluation,
    EvaluationScheme,
    EvaluationScore,
    EvaluatorKind,
    Event,
    Passport,
    PassportStatus,
    Project,
    User,
)
from app.modules import audit, feed
from app.modules.auth.principal import Principal
from app.modules.events.service import require_open
from app.modules.gamification.service import award
from app.modules.projects.service import current_scheme


class Paused(AppError):
    status_code = 423


@dataclass
class SubmitResult:
    evaluation: Evaluation
    replayed: bool
    new_badges: list[BadgeDefinition]


def active_alerts_for(db: Session, event_id: int, school_id: int | None, class_id: int | None) -> list[Alert]:
    """Whole-school alerts reach every class; class alerts only that class. Free visitors: none."""
    if school_id is None:
        return []
    q = select(Alert).where(
        Alert.event_id == event_id,
        Alert.school_id == school_id,
        Alert.ended_at.is_(None),
        or_(Alert.class_id.is_(None), Alert.class_id == class_id),
    )
    return list(db.scalars(q.order_by(Alert.id.desc())))


def project_by_stand(db: Session, event_id: int, stand_token: str) -> Project:
    p = db.scalar(
        select(Project).where(
            Project.stand_token == normalize_code(stand_token), Project.event_id == event_id, Project.is_active
        )
    )
    if p is None:
        raise NotFound("stand_not_found", "Código de estande não encontrado. Confira o código no cartaz do projeto.")
    return p


def validate_scores(scheme: EvaluationScheme, scores: list[int]) -> None:
    """Exactly one integer per criterion inside the scale. Booleans are rejected (legacy defect D5)."""
    ok = (
        isinstance(scores, list)
        and len(scores) == len(scheme.criteria)
        and all(type(s) is int and scheme.scale_min <= s <= scheme.scale_max for s in scores)
    )
    if not ok:
        raise AppError(
            "invalid_scores",
            f"Responda todos os critérios com notas de {scheme.scale_min} a {scheme.scale_max}.",
            status_code=422,
        )


def weighted_mean(criteria: list[Criterion], scores: list[int]) -> Decimal:
    num = sum(Fraction(c.weight) * s for c, s in zip(criteria, scores, strict=True))
    den = sum(Fraction(c.weight) for c in criteria)
    return _to_decimal(Fraction(num) / Fraction(den))


def _to_decimal(f: Fraction) -> Decimal:
    return (Decimal(f.numerator) / Decimal(f.denominator)).quantize(Decimal("0.000001"))


def _insert(
    db: Session,
    *,
    event_id: int,
    project: Project,
    scheme: EvaluationScheme,
    scores: list[int],
    passport_id: int | None = None,
    judge: User | None = None,
) -> Evaluation:
    ev = Evaluation(
        event_id=event_id,
        evaluator_kind=EvaluatorKind.JUDGE if judge else EvaluatorKind.VISITOR,
        passport_id=passport_id,
        judge_user_id=judge.id if judge else None,
        project_id=project.id,
        scheme_id=scheme.id,
        total=sum(scores),
        weighted_mean=weighted_mean(scheme.criteria, scores),
    )
    ev.scores = [
        EvaluationScore(criterion_id=c.id, position=c.position, score=s)
        for c, s in zip(scheme.criteria, scores, strict=True)
    ]
    db.add(ev)
    db.flush()
    return ev


def _same(db: Session, ev: Evaluation, scheme_id: int, scores: list[int]) -> bool:
    return ev.scheme_id == scheme_id and [s.score for s in ev.scores] == scores


def submit_visitor(db: Session, visitor: Principal, stand_token: str, scores: list[int]) -> SubmitResult:
    assert visitor.passport is not None
    event = db.scalar(
        select(Event)
        .where(Event.id == visitor.passport.event_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    assert event is not None
    require_open(event)
    passport = db.scalar(
        select(Passport)
        .where(Passport.id == visitor.passport.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert passport is not None
    if passport.status is not PassportStatus.ACTIVATED:
        raise Forbidden("passport_not_active", "Este passaporte não está ativo. Procure a organização.")
    project = project_by_stand(db, event.id, stand_token)
    if active_alerts_for(db, event.id, passport.school_id, passport.class_id):
        raise Paused("evaluations_paused", "Avaliações pausadas: sua escola foi chamada para retornar ao ônibus.")
    scheme = current_scheme(db, project)
    existing = db.scalar(
        select(Evaluation).where(Evaluation.passport_id == passport.id, Evaluation.project_id == project.id)
    )
    if existing is not None:
        if _same(db, existing, scheme.id, scores):
            return SubmitResult(existing, replayed=True, new_badges=[])  # idempotent resend
        raise Conflict(
            "already_evaluated",
            "Este passaporte já avaliou este projeto. A média e o progresso não foram alterados.",
        )
    validate_scores(scheme, scores)
    ev = _insert(db, event_id=event.id, project=project, scheme=scheme, scores=scores, passport_id=passport.id)
    new = award(db, event, passport, ev.id)
    feed.publish(db, event.id, "evaluation.created", project_id=project.id, payload={"project_id": project.id})
    return SubmitResult(ev, replayed=False, new_badges=new)


def submit_judge(db: Session, judge: Principal, event: Event, project: Project, scores: list[int]) -> SubmitResult:
    assert judge.user is not None
    db.refresh(event, with_for_update={"read": True})
    require_open(event)
    if not project.is_active:
        raise NotFound("project_not_found", "Projeto não encontrado.")
    scheme = current_scheme(db, project)
    existing = db.scalar(
        select(Evaluation).where(Evaluation.judge_user_id == judge.user.id, Evaluation.project_id == project.id)
    )
    if existing is not None:
        if _same(db, existing, scheme.id, scores):
            return SubmitResult(existing, replayed=True, new_badges=[])
        raise Conflict("already_evaluated", "Você já avaliou este projeto.")
    validate_scores(scheme, scores)
    ev = _insert(db, event_id=event.id, project=project, scheme=scheme, scores=scores, judge=judge.user)
    audit.record(db, judge, "jury.evaluate", "project", project.id, event_id=event.id)
    return SubmitResult(ev, replayed=False, new_badges=[])


# ----------------------------------------------------------------------------- aggregation
@dataclass
class CriterionStats:
    criterion_id: int
    label: str
    mean: float | None
    distribution: dict[int, int]


@dataclass
class SchemeStats:
    scheme_id: int
    version: int
    evaluations: int
    criteria: list[CriterionStats]


@dataclass
class ProjectStats:
    project_id: int
    evaluations: int
    total_points: int
    mean_exact: Fraction | None  # average of per-evaluation weighted means
    mean: float | None  # legacy display precision: round(x, 2)
    schemes: list[SchemeStats]


def project_stats(db: Session, project: Project, kind: EvaluatorKind = EvaluatorKind.VISITOR) -> ProjectStats:
    evs = list(
        db.scalars(select(Evaluation).where(Evaluation.project_id == project.id, Evaluation.evaluator_kind == kind))
    )
    n = len(evs)
    means = _exact_means(db, [e.id for e in evs])
    exact = sum(means.values(), Fraction(0)) / n if n else None
    schemes: list[SchemeStats] = []
    scheme_rows = db.scalars(
        select(EvaluationScheme).where(EvaluationScheme.project_id == project.id).order_by(EvaluationScheme.version)
    )
    for s in scheme_rows:
        mine = [e for e in evs if e.scheme_id == s.id]
        if not mine and s.id != project.current_scheme_id:
            continue
        crit = []
        for c in s.criteria:
            vals = [sc.score for e in mine for sc in e.scores if sc.criterion_id == c.id]
            dist = {v: 0 for v in range(s.scale_min, s.scale_max + 1)}
            for v in vals:
                dist[v] += 1
            crit.append(CriterionStats(c.id, c.label, round(sum(vals) / len(vals), 2) if vals else None, dist))
        schemes.append(SchemeStats(s.id, s.version, len(mine), crit))
    return ProjectStats(
        project_id=project.id,
        evaluations=n,
        total_points=sum(e.total for e in evs),
        mean_exact=exact,
        mean=round(float(exact), 2) if exact is not None else None,
        schemes=schemes,
    )


def _exact_means(
    db: Session,
    evaluation_ids: list[int] | None = None,
    event_id: int | None = None,
    kind: EvaluatorKind = EvaluatorKind.VISITOR,
) -> dict[int, Fraction]:
    """evaluation_id -> exact weighted mean sum(w*s)/sum(w), using PostgreSQL numeric (exact) sums.

    The stored ``weighted_mean`` is rounded to 6 places for display/reports only; eligibility
    must not depend on rounding, so rankings always use these exact values.
    """
    q = (
        select(
            EvaluationScore.evaluation_id,
            func.sum(Criterion.weight * EvaluationScore.score),
            func.sum(Criterion.weight),
        )
        .join(Criterion, Criterion.id == EvaluationScore.criterion_id)
        .group_by(EvaluationScore.evaluation_id)
    )
    if evaluation_ids is not None:
        if not evaluation_ids:
            return {}
        q = q.where(EvaluationScore.evaluation_id.in_(evaluation_ids))
    if event_id is not None:
        q = q.join(Evaluation, Evaluation.id == EvaluationScore.evaluation_id).where(
            Evaluation.event_id == event_id, Evaluation.evaluator_kind == kind
        )
    return {eid: Fraction(Decimal(num)) / Fraction(Decimal(den)) for eid, num, den in db.execute(q)}


def stats_for_event(
    db: Session, event_id: int, kind: EvaluatorKind = EvaluatorKind.VISITOR
) -> dict[int, tuple[int, int, Fraction]]:
    """project_id -> (evaluations, total points, exact mean). Two queries, no N+1."""
    means = _exact_means(db, event_id=event_id, kind=kind)
    rows = db.execute(
        select(Evaluation.id, Evaluation.project_id, Evaluation.total).where(
            Evaluation.event_id == event_id, Evaluation.evaluator_kind == kind
        )
    )
    acc: dict[int, list] = {}
    for eid, pid, total in rows:
        a = acc.setdefault(pid, [0, 0, Fraction(0)])
        a[0] += 1
        a[1] += total
        a[2] += means[eid]
    return {pid: (n, t, m / n) for pid, (n, t, m) in acc.items()}
