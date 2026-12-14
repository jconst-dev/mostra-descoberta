"""Declarative badge rules. Pure functions: no eval, no admin-provided code.

The nine default badges reproduce the legacy ``compute_badges`` (server.py) exactly;
they depend only on *which* projects a passport evaluated, never on the scores given.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.database.models import BadgeRule


@dataclass(frozen=True)
class BadgeSpec:
    key: str
    icon: str
    name: str
    description: str
    rule: BadgeRule
    threshold: int = 1
    is_main: bool = False


def default_badges(goal: int = 3) -> list[BadgeSpec]:
    R = BadgeRule
    return [
        BadgeSpec("primeira", "🔍", "Primeira descoberta", "Avalie seu primeiro projeto.", R.EVALUATED_COUNT, 1),
        BadgeSpec(
            "conheca3", "🏅", "Conheça três", f"Avalie {goal} projetos diferentes.", R.EVALUATED_COUNT, goal, True
        ),
        BadgeSpec("explorador", "🧭", "Explorador", "Avalie 5 projetos diferentes.", R.EVALUATED_COUNT, 5),
        BadgeSpec(
            "maratonista", "🏃", "Maratonista da ciência", "Avalie 10 projetos diferentes.", R.EVALUATED_COUNT, 10
        ),
        BadgeSpec(
            "ponte", "🌉", "Ponte entre cursos", "Avalie projetos de 2 cursos diferentes.", R.DISTINCT_COURSES, 2
        ),
        BadgeSpec("multi", "🌐", "Multidisciplinar", "Avalie projetos de 3 cursos diferentes.", R.DISTINCT_COURSES, 3),
        BadgeSpec(
            "curso", "🎓", "Curso completo", "Avalie todos os projetos de um curso (mínimo 2).", R.COMPLETE_COURSE, 2
        ),
        BadgeSpec("pioneiro", "🚀", "Pioneiro", "Esteja entre os 10 primeiros a concluir o desafio.", R.PIONEER, 10),
        BadgeSpec("mostra", "🌟", "Mostra completa", "Avalie todos os projetos da mostra.", R.ALL_PROJECTS, 1),
    ]


@dataclass(frozen=True)
class VisitFacts:
    """Everything a rule may look at. Scores are deliberately absent."""

    evaluated: frozenset[int]  # project ids evaluated by the passport
    course_of: dict[int, int | None]  # every active project of the event -> course id
    completed_rank: int | None  # 1-based order in which the passport reached the challenge goal


def earned(rule: BadgeRule, threshold: int, facts: VisitFacts) -> bool:
    n = len(facts.evaluated)
    if rule is BadgeRule.EVALUATED_COUNT:
        return n >= threshold
    if rule is BadgeRule.DISTINCT_COURSES:
        courses = {facts.course_of.get(p) for p in facts.evaluated} - {None}
        return len(courses) >= threshold
    if rule is BadgeRule.COMPLETE_COURSE:
        by_course: dict[int, set[int]] = {}
        for pid, cid in facts.course_of.items():
            if cid is not None:
                by_course.setdefault(cid, set()).add(pid)
        return any(len(ps) >= threshold and ps <= facts.evaluated for ps in by_course.values())
    if rule is BadgeRule.PIONEER:
        return facts.completed_rank is not None and facts.completed_rank <= threshold
    if rule is BadgeRule.ALL_PROJECTS:
        return bool(facts.course_of) and set(facts.course_of) <= facts.evaluated
    raise ValueError(f"unknown rule {rule}")
