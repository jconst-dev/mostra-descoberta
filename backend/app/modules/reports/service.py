"""Indicators, tabular exports (CSV/XLSX), PDF reports and printable cards/posters.

Denominators (documented in docs/business-rules.md):
* ``completion_pct`` = passports that reached the challenge goal / passports issued (legacy
  indicator, revoked excluded);
* ``completion_pct_of_activated`` = same numerator / activated passports.
Hours are bucketed in the event time zone.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.models import (
    Course,
    Evaluation,
    EvaluationScore,
    EvaluatorKind,
    Event,
    Passport,
    PassportStatus,
    Project,
    School,
    SchoolClass,
)
from app.modules.ranking.service import ranking

MAX_EXPORT_ROWS = 200_000
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: object) -> object:
    """Neutralizes spreadsheet formula injection (OWASP CSV injection)."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


# ----------------------------------------------------------------------------- indicators
def indicators(db: Session, event: Event) -> dict:
    status_counts = dict(
        db.execute(
            select(Passport.status, func.count()).where(Passport.event_id == event.id).group_by(Passport.status)
        ).all()
    )
    issued = sum(n for s, n in status_counts.items() if s is not PassportStatus.REVOKED)
    activated = status_counts.get(PassportStatus.ACTIVATED, 0)
    visitor = (Evaluation.event_id == event.id) & (Evaluation.evaluator_kind == EvaluatorKind.VISITOR)
    per_passport = (
        select(Evaluation.passport_id, func.count().label("n")).where(visitor).group_by(Evaluation.passport_id)
    )
    sub = per_passport.subquery()
    participants = db.scalar(select(func.count()).select_from(sub)) or 0
    completed = db.scalar(select(func.count()).select_from(sub).where(sub.c.n >= event.challenge_goal)) or 0
    n_evals = db.scalar(select(func.count()).where(visitor)) or 0
    visited = db.scalar(select(func.count(func.distinct(Evaluation.project_id))).where(visitor)) or 0
    projects = db.scalar(select(func.count()).where(Project.event_id == event.id, Project.is_active)) or 0
    tz = ZoneInfo(event.timezone)
    hours: dict[str, int] = {}
    for (created,) in db.execute(select(Evaluation.created_at).where(visitor)):
        key = created.astimezone(tz).strftime("%Y-%m-%d %H:00")
        hours[key] = hours.get(key, 0) + 1
    dist = dict(
        db.execute(
            select(EvaluationScore.score, func.count())
            .join(Evaluation, Evaluation.id == EvaluationScore.evaluation_id)
            .where(visitor)
            .group_by(EvaluationScore.score)
        ).all()
    )
    by_course = [
        {"course": name or "Sem curso", "projects": np, "evaluations": ne}
        for name, np, ne in db.execute(
            select(Course.name, func.count(func.distinct(Project.id)), func.count(Evaluation.id))
            .select_from(Project)
            .outerjoin(Course, Course.id == Project.course_id)
            .outerjoin(Evaluation, (Evaluation.project_id == Project.id) & visitor)
            .where(Project.event_id == event.id, Project.is_active)
            .group_by(Course.name)
            .order_by(Course.name)
        ).all()
    ]
    pct = lambda a, b: round(a * 100 / b, 1) if b else 0.0  # noqa: E731
    return {
        "passports": {s.value: status_counts.get(s, 0) for s in PassportStatus},
        "issued": issued,
        "activated": activated,
        "participants": participants,
        "completed": completed,
        "completion_pct": pct(completed, issued),
        "completion_pct_of_activated": pct(completed, activated),
        "completion_target_pct": event.completion_target_pct,
        "evaluations": n_evals,
        "projects": projects,
        "projects_visited": visited,
        "evaluations_by_hour": [{"hour": h, "evaluations": n} for h, n in sorted(hours.items())],
        "peak_hour": max(hours.items(), key=lambda kv: kv[1])[0] if hours else None,
        "score_distribution": {str(k): dist.get(k, 0) for k in range(1, 6)},
        "by_course": by_course,
        "timezone": event.timezone,
    }


# ----------------------------------------------------------------------------- datasets
@dataclass
class Dataset:
    name: str
    header: list[str]
    rows: Iterable[list[object]]


def _local(dt: datetime | None, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S") if dt else ""


def dataset(db: Session, event: Event, name: str) -> Dataset:
    tz = ZoneInfo(event.timezone)
    if name == "ranking":
        rows = ranking(db, event)
        return Dataset(
            name,
            ["posicao", "codigo", "projeto", "equipe", "curso", "media", "avaliacoes", "pontos", "elegivel"],
            (
                [
                    r.position or "",
                    r.code,
                    r.title,
                    r.team_name,
                    r.course or "",
                    r.mean if r.mean is not None else "",
                    r.evaluations,
                    r.total_points,
                    "sim" if r.eligible else "não",
                ]
                for r in rows
            ),
        )
    if name == "evaluations":  # anonymous: no passport code
        q = (
            select(Evaluation, Project.code, School.name, SchoolClass.name)
            .join(Project, Project.id == Evaluation.project_id)
            .join(Passport, Passport.id == Evaluation.passport_id)
            .outerjoin(School, School.id == Passport.school_id)
            .outerjoin(SchoolClass, SchoolClass.id == Passport.class_id)
            .where(Evaluation.event_id == event.id, Evaluation.evaluator_kind == EvaluatorKind.VISITOR)
            .order_by(Evaluation.id)
            .limit(MAX_EXPORT_ROWS)
            .execution_options(yield_per=1000)
        )
        return Dataset(
            name,
            ["projeto", "notas", "total", "media_ponderada", "escola", "turma", "data_hora"],
            (
                [
                    code,
                    " ".join(str(s.score) for s in e.scores),
                    e.total,
                    str(e.weighted_mean),
                    school or "",
                    klass or "",
                    _local(e.created_at, tz),
                ]
                for e, code, school, klass in db.execute(q)
            ),
        )
    if name == "projects":
        q = (
            select(Project, Course.name)
            .outerjoin(Course, Course.id == Project.course_id)
            .where(Project.event_id == event.id)
            .order_by(Project.code)
        )
        return Dataset(
            name,
            ["codigo", "projeto", "equipe", "curso", "local", "ativo"],
            (
                [p.code, p.title, p.team_name, c or "", p.location, "sim" if p.is_active else "não"]
                for p, c in db.execute(q)
            ),
        )
    if name == "passports":  # contains credentials: organizers only (enforced by the API)
        q = (
            select(Passport, School.name, SchoolClass.name)
            .outerjoin(School, School.id == Passport.school_id)
            .outerjoin(SchoolClass, SchoolClass.id == Passport.class_id)
            .where(Passport.event_id == event.id)
            .order_by(Passport.id)
            .limit(MAX_EXPORT_ROWS)
        )
        return Dataset(
            name,
            ["codigo", "situacao", "escola", "turma", "emitido", "entregue", "ativado"],
            (
                [
                    p.code,
                    p.status.value,
                    s or "",
                    c or "",
                    _local(p.created_at, tz),
                    _local(p.delivered_at, tz),
                    _local(p.activated_at, tz),
                ]
                for p, s, c in db.execute(q)
            ),
        )
    raise AppError("unknown_dataset", "Relatório desconhecido.", status_code=404)


def csv_stream(ds: Dataset) -> Iterator[str]:
    buf = io.StringIO()
    w = csv.writer(buf)
    buf.write("﻿")  # BOM: Excel opens UTF-8 correctly
    w.writerow(ds.header)
    for i, row in enumerate(ds.rows):
        w.writerow([safe_cell(v) for v in row])
        if i % 500 == 0:
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate()
    yield buf.getvalue()


def xlsx_bytes(ds: Dataset) -> bytes:
    from openpyxl import Workbook

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(ds.name[:31])
    ws.append(ds.header)
    for row in ds.rows:
        ws.append([safe_cell(v) for v in row])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ----------------------------------------------------------------------------- PDF
def _pdf_canvas():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    return buf, canvas.Canvas(buf, pagesize=A4), A4


def ranking_pdf(db: Session, event: Event) -> bytes:
    buf, c, (w, h) = _pdf_canvas()
    c.setTitle(f"Ranking - {event.name}")
    y = h - 60
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, y, f"Ranking · {event.name}")
    y -= 20
    c.setFont("Helvetica", 9)
    c.drawString(
        40,
        y,
        f"Entram: {event.ranking_min_evaluations}+ avaliações OU média ≥ {event.ranking_min_score} "
        f"com {event.ranking_min_evaluations_for_score}+ avaliações. Empates dividem a posição.",
    )
    y -= 24
    for r in ranking(db, event):
        if not r.eligible:
            continue
        if y < 60:
            c.showPage()
            y = h - 60
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, y, f"{r.position}º")
        c.setFont("Helvetica", 11)
        c.drawString(80, y, f"{r.code} · {r.title}"[:70])
        c.drawRightString(w - 40, y, f"média {r.mean} · {r.evaluations} aval.")
        y -= 18
    c.save()
    return buf.getvalue()


def _qr(c, data: str, x: float, y: float, size: float) -> None:
    """Draws a QR code (generated locally with segno) as filled squares on the PDF canvas."""
    import segno

    matrix = list(segno.make(data, error="m").matrix_iter(border=2))
    cell = size / len(matrix)
    c.setFillGray(0)
    for row_i, row in enumerate(matrix):
        for col_i, dark in enumerate(row):
            if dark:
                c.rect(x + col_i * cell, y + size - (row_i + 1) * cell, cell, cell, stroke=0, fill=1)


def passport_cards_pdf(db: Session, event: Event, base_url: str, status: PassportStatus | None) -> bytes:
    """8 cards per A4 page; QR opens the visitor page with the code in the URL fragment
    (never sent to the server or written to access logs)."""
    q = select(Passport).where(Passport.event_id == event.id).order_by(Passport.id).limit(2000)
    if status is not None:
        q = q.where(Passport.status == status)
    buf, c, (w, h) = _pdf_canvas()
    c.setTitle(f"Passaportes - {event.name}")
    cw, ch = (w - 60) / 2, (h - 60) / 4
    for i, p in enumerate(db.scalars(q)):
        if i and i % 8 == 0:
            c.showPage()
        col, row = i % 2, (i % 8) // 2
        x, y = 30 + col * cw, h - 30 - (row + 1) * ch
        c.rect(x + 4, y + 4, cw - 8, ch - 8)
        _qr(c, f"{base_url.rstrip('/')}/#p={p.code}", x + 14, y + 20, ch - 40)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(x + ch - 10, y + ch - 40, "Passaporte da Descoberta")
        c.setFont("Helvetica", 9)
        c.drawString(x + ch - 10, y + ch - 56, event.name[:40])
        c.setFont("Courier-Bold", 14)
        c.drawString(x + ch - 10, y + 30, p.code)
    c.save()
    return buf.getvalue()


def posters_pdf(db: Session, event: Event, base_url: str) -> bytes:
    """One poster per active project with the stand QR (fragment link) and the typed fallback code."""
    buf, c, (w, h) = _pdf_canvas()
    c.setTitle(f"Cartazes - {event.name}")
    rows = list(
        db.scalars(select(Project).where(Project.event_id == event.id, Project.is_active).order_by(Project.code))
    )
    for i, p in enumerate(rows):
        if i:
            c.showPage()
        c.setFont("Helvetica-Bold", 26)
        c.drawCentredString(w / 2, h - 90, p.title[:40])
        c.setFont("Helvetica", 14)
        c.drawCentredString(w / 2, h - 118, f"{p.code} · {p.team_name}"[:70])
        _qr(c, f"{base_url.rstrip('/')}/avaliar#t={p.stand_token}", (w - 320) / 2, h - 470, 320)
        c.setFont("Helvetica", 14)
        c.drawCentredString(w / 2, h - 510, "Aponte a câmera do passaporte para avaliar este projeto")
        c.setFont("Courier-Bold", 28)
        c.drawCentredString(w / 2, h - 560, p.stand_token)
        c.setFont("Helvetica", 10)
        c.drawCentredString(w / 2, 60, "Ou digite o código acima em “Avaliar projeto”.")
    if not rows:
        c.drawString(40, h - 60, "Nenhum projeto ativo.")
    c.save()
    return buf.getvalue()
