"""Aggregates module routers under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.modules.auth.deps import check_origin


def register_routers(api: APIRouter) -> None:
    from app.modules.auth import api as auth_api
    from app.modules.evaluations import api as evaluations_api
    from app.modules.events import api as events_api
    from app.modules.notifications import api as notifications_api
    from app.modules.passports import api as passports_api
    from app.modules.projects import api as projects_api
    from app.modules.raffles import api as raffles_api
    from app.modules.realtime import api as realtime_api
    from app.modules.reports import api as reports_api
    from app.modules.schools import api as schools_api

    routers = (
        auth_api.router,
        auth_api.users_router,
        events_api.router,
        projects_api.router,
        passports_api.router,
        passports_api.visitor_router,
        evaluations_api.visitor_router,
        evaluations_api.team_router,
        evaluations_api.router,
        schools_api.router,
        raffles_api.router,
        notifications_api.router,
        reports_api.router,
        reports_api.team_router,
        realtime_api.router,
    )
    for router in routers:
        api.include_router(router, dependencies=[Depends(check_origin)])
