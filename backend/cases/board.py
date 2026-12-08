"""The project board: the project's cases in one column per review step.

Columns follow the project's workflow steps in order. A retired step only
gets a column while cases still sit in it, and cases that are not at any step
of this workflow yet (for example a case just added to the project) are in a
leading "no step" column, shown only when it has cases.

Each column carries its total and at most ``per_column`` of its most recently
updated cases, so a large project still loads in a bounded number of rows.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Count, OuterRef, QuerySet, Subquery

from projects.models import Project
from projects.workflows import steps
from tagging.models import Tag, TagCategory

from .models import Case, CaseTag

COLUMN_DEFAULT_LIMIT = 50
COLUMN_MAX_LIMIT = 200


@dataclass(frozen=True)
class Column:
    step: Tag | None
    total: int
    cases: list[Case]


@dataclass(frozen=True)
class Board:
    project: Project
    workflow: TagCategory
    columns: list[Column]


def clamp_limit(raw: object) -> int:
    try:
        value = int(raw)
    except TypeError, ValueError:
        return COLUMN_DEFAULT_LIMIT
    return max(1, min(value, COLUMN_MAX_LIMIT))


def cases_with_step(project: Project) -> QuerySet[Case]:
    """The project's cases, each annotated with ``step_id``: the pk of its
    tag from the project's workflow, or NULL."""
    current = CaseTag.objects.filter(
        entity=OuterRef("pk"), tag__category_id=project.workflow_id
    ).values("tag_id")[:1]
    return Case.objects.filter(project=project).annotate(step_id=Subquery(current))


def counts_by_step(cases: QuerySet[Case]) -> dict[int | None, int]:
    # order_by() clears Case.Meta.ordering, which would otherwise split groups.
    rows = cases.order_by().values("step_id").annotate(n=Count("pk"))
    return {row["step_id"]: row["n"] for row in rows}


def column_cases(cases: QuerySet[Case], step_id: int | None, limit: int) -> list[Case]:
    selected = (
        cases.filter(step_id__isnull=True) if step_id is None else cases.filter(step_id=step_id)
    )
    return list(
        selected.select_related("project", "assignee").order_by("-updated_at", "-id")[:limit]
    )


def wanted_columns(all_steps: list[Tag], counts: dict[int | None, int]) -> list[Tag | None]:
    """Which columns to show, in order: the "no step" column if it has cases,
    every active step, and retired steps that still hold cases."""
    columns: list[Tag | None] = [None] if counts.get(None) else []
    columns += [s for s in all_steps if s.is_active or counts.get(s.pk)]
    return columns


def project_board(project: Project, *, per_column: object = COLUMN_DEFAULT_LIMIT) -> Board:
    limit = clamp_limit(per_column)
    cases = cases_with_step(project)
    counts = counts_by_step(cases)
    columns = [
        Column(
            step=step,
            total=counts.get(step.pk if step else None, 0),
            cases=column_cases(cases, step.pk if step else None, limit),
        )
        for step in wanted_columns(steps(project.workflow), counts)
    ]
    return Board(project=project, workflow=project.workflow, columns=columns)
