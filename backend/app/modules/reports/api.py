"""Report endpoints. Every export is scoped to one event and requires the organizer role
(team members get their own project's CSV)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.models import Evaluation, EvaluatorKind, PassportStatus
from app.database.session import get_db
from app.modules.auth.deps import current_team, current_user, settings_dep
from app.modules.auth.principal import ORGANIZER, Principal
from app.modules.events.service import get_event
from app.modules.reports import service

router = APIRouter(prefix="/events/{event_id}", tags=["reports"])
team_router = APIRouter(prefix="/team", tags=["team"])

_NO_STORE = {"Cache-Control": "no-store"}


def _download(data: bytes, filename: str, media: str) -> Response:
    return Response(
        data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"', **_NO_STORE}
    )


@router.get("/reports/indicators")
def indicators(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> dict:
    e = get_event(db, p, event_id, *ORGANIZER)
    return service.indicators(db, e)


@router.get("/exports/{dataset}.{fmt}")
def export(
    event_id: int,
    dataset: Literal["ranking", "evaluations", "projects", "passports"],
    fmt: Literal["csv", "xlsx", "pdf"],
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    name = f"{e.slug}-{dataset}.{fmt}"
    if fmt == "pdf":
        if dataset != "ranking":
            return Response(status_code=404)
        return _download(service.ranking_pdf(db, e), name, "application/pdf")
    ds = service.dataset(db, e, dataset)
    if fmt == "xlsx":
        return _download(
            service.xlsx_bytes(ds), name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    ds.rows = list(ds.rows)  # read inside the request's session; bounded by MAX_EXPORT_ROWS
    return StreamingResponse(
        service.csv_stream(ds),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"', **_NO_STORE},
    )


@router.get("/print/passports.pdf")
def print_passports(
    event_id: int,
    status: PassportStatus | None = PassportStatus.ISSUED,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
    settings: Settings = Depends(settings_dep),
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    return _download(
        service.passport_cards_pdf(db, e, settings.public_base_url, status),
        f"{e.slug}-passaportes.pdf",
        "application/pdf",
    )


@router.get("/print/posters.pdf")
def print_posters(
    event_id: int,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
    settings: Settings = Depends(settings_dep),
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    return _download(service.posters_pdf(db, e, settings.public_base_url), f"{e.slug}-cartazes.pdf", "application/pdf")


@team_router.get("/export.csv")
def team_export(db: Session = Depends(get_db), t: Principal = Depends(current_team)) -> StreamingResponse:
    assert t.project is not None

    evs = db.scalars(
        select(Evaluation)
        .where(Evaluation.project_id == t.project.id, Evaluation.evaluator_kind == EvaluatorKind.VISITOR)
        .order_by(Evaluation.id)
    )
    ds = service.Dataset(
        "avaliacoes",
        ["notas", "total", "data_hora_utc"],
        [[" ".join(str(s.score) for s in e.scores), e.total, e.created_at.isoformat()] for e in evs],
    )
    return StreamingResponse(
        service.csv_stream(ds),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="avaliacoes.csv"', **_NO_STORE},
    )
