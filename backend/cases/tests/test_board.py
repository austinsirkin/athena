"""The project board: one column per review step, newest cases first."""

from __future__ import annotations

import pytest

from cases.board import COLUMN_MAX_LIMIT, clamp_limit, project_board
from cases.services import create_case
from cases.testing import walk_to
from projects.services import create_project
from projects.workflows import steps
from tagging import services as tags
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin, workflow):
    return create_project(admin, name="Cardiology", workflow=workflow.public_id)


@pytest.fixture
def step(workflow):
    triage, review, approved = steps(workflow)
    return {"triage": triage, "review": review, "approved": approved}


def add_case(actor, project, title, step=None):
    case = create_case(actor, title=title, project=project.public_id)
    if step is not None:
        walk_to(actor, case, step)
    return case


def column_names(board):
    return [c.step.name if c.step else None for c in board.columns]


def titles(column):
    return [c.title for c in column.cases]


def test_empty_project_has_one_column_per_active_step(project):
    board = project_board(project)
    assert column_names(board) == ["Triage", "Clinical review", "Approved"]
    assert all(c.total == 0 and c.cases == [] for c in board.columns)
    assert board.workflow == project.workflow


def test_cases_sit_in_their_step_column_newest_first(admin, creator, project, step):
    add_case(creator, project, "old", step["triage"])
    add_case(creator, project, "new", step["triage"])
    add_case(admin, project, "done", step["approved"])
    board = project_board(project)
    triage, review, approved = board.columns
    assert titles(triage) == ["new", "old"] and triage.total == 2
    assert titles(review) == [] and review.total == 0
    assert titles(approved) == ["done"]


def test_cases_without_a_step_get_a_leading_column(creator, project, step):
    add_case(creator, project, "unsorted")
    add_case(creator, project, "sorted", step["review"])
    board = project_board(project)
    assert column_names(board) == [None, "Triage", "Clinical review", "Approved"]
    assert titles(board.columns[0]) == ["unsorted"]


def test_a_step_from_another_workflow_counts_as_no_step(admin, creator, project):
    other = new_workflow(admin, name="Other flow", steps=("Elsewhere",))
    (elsewhere,) = steps(other)
    add_case(admin, project, "foreign", elsewhere)
    board = project_board(project)
    assert column_names(board)[0] is None and titles(board.columns[0]) == ["foreign"]


def test_other_projects_and_unfiled_cases_are_not_on_the_board(admin, creator, project, step):
    other = create_project(admin, name="Oncology", workflow=project.workflow.public_id)
    add_case(creator, other, "other project", step["triage"])
    create_case(creator, title="no project", tags=[step["triage"].public_id])
    assert all(c.total == 0 for c in project_board(project).columns)


def test_retired_step_shows_only_while_it_holds_cases(admin, creator, project, step):
    case = add_case(creator, project, "stuck", step["review"])
    tags.update_tag(admin, step["review"].public_id, {"is_active": False})
    assert column_names(project_board(project)) == ["Triage", "Clinical review", "Approved"]
    tags.set_tags(admin, "case", case.public_id, [step["approved"].public_id])  # next active step
    assert column_names(project_board(project)) == ["Triage", "Approved"]


def test_per_column_limit_keeps_the_total(creator, project, step):
    for n in range(4):
        add_case(creator, project, f"case {n}", step["triage"])
    triage = project_board(project, per_column=2).columns[0]
    assert triage.total == 4 and titles(triage) == ["case 3", "case 2"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 50), ("x", 50), (0, 1), (-5, 1), (10, 10), ("7", 7), (10_000, COLUMN_MAX_LIMIT)],
)
def test_clamp_limit(raw, expected):
    assert clamp_limit(raw) == expected


def test_board_query_count_does_not_grow_with_cases(
    creator, project, step, django_assert_max_num_queries
):
    for n in range(6):
        add_case(creator, project, f"case {n}", step["triage"])
    with django_assert_max_num_queries(6):
        project_board(project)
