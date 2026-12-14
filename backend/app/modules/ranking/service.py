"""Visitor ranking, policy ``legacy-v1`` (equivalent to server.py + admin.html ranking()).

* mean of a project = average of the per-evaluation weighted means (equals the legacy
  ``sum(totals) / (n * criteria)`` for unit weights and a single criteria version);
* eligible if ``n >= min_evaluations`` OR (``n >= min_evaluations_for_score`` AND
  ``mean >= min_score``), evaluated on the exact mean (no display rounding);
* order: displayed mean (``round(mean, 2)``, legacy precision) desc, then n desc;
  equal displayed means share the position (competition ranking 1, 2, 2, 2, 5).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Course, EvaluatorKind, Event, Project
from app.modules.evaluations.service import stats_for_event


@dataclass
class RankRow:
    project_id: int
    code: str
    title: str
    team_name: str
    course_id: int | None
    course: str | None
    evaluations: int
    total_points: int
    mean: float | None
    by_evaluations: bool
    by_score: bool
    position: int | None

    @property
    def eligible(self) -> bool:
        return self.by_evaluations or self.by_score


def eligibility(event: Event, n: int, mean: Fraction | None) -> tuple[bool, bool]:
    by_n = n >= event.ranking_min_evaluations
    by_score = (
        mean is not None and n >= event.ranking_min_evaluations_for_score and mean >= Fraction(event.ranking_min_score)
    )
    return by_n, by_score


def assign_positions(rows: list[RankRow]) -> list[RankRow]:
    eligible = sorted((r for r in rows if r.eligible), key=lambda r: (-(r.mean or 0), -r.evaluations, r.code))
    pos, last = 0, None
    for i, r in enumerate(eligible):
        if r.mean != last:
            pos, last = i + 1, r.mean
        r.position = pos
    rest = sorted((r for r in rows if not r.eligible), key=lambda r: (-(r.mean if r.mean is not None else -1), r.code))
    return eligible + rest


def ranking(
    db: Session,
    event: Event,
    course_id: int | None = None,
    without_course: bool = False,
    kind: EvaluatorKind = EvaluatorKind.VISITOR,
) -> list[RankRow]:
    stats = stats_for_event(db, event.id, kind)
    courses = dict(db.execute(select(Course.id, Course.name).where(Course.event_id == event.id)).all())
    q = select(Project).where(Project.event_id == event.id, Project.is_active)
    if course_id is not None:
        q = q.where(Project.course_id == course_id)
    elif without_course:
        q = q.where(Project.course_id.is_(None))
    rows = []
    for p in db.scalars(q):
        n, total, mean = stats.get(p.id, (0, 0, None))
        by_n, by_score = eligibility(event, n, mean)
        rows.append(
            RankRow(
                project_id=p.id,
                code=p.code,
                title=p.title,
                team_name=p.team_name,
                course_id=p.course_id,
                course=courses.get(p.course_id) if p.course_id else None,
                evaluations=n,
                total_points=total,
                mean=round(float(mean), 2) if mean is not None else None,
                by_evaluations=by_n,
                by_score=bool(by_score),
                position=None,
            )
        )
    return assign_positions(rows)
