"""Completion is durable: workflow edits cannot silently reopen approved cases
or complete cases nobody approved (``cases.review.protect_completion``)."""

from __future__ import annotations

import pytest

from cases.review import (
    cases_on,
    plural_cases,
    protect_completion,
    review_status,
    would_complete_message,
    would_reopen_message,
)
from cases.services import create_case
from cases.testing import walk_to
from core.exceptions import Conflict
from projects.services import create_project
from projects.workflows import steps
from tagging import rules
from tagging.models import Tag
from tagging.rules import StepOrderChange
from tagging.services import create_category, create_tag, update_tag

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin, workflow):
    return create_project(admin, name="Cardiology", workflow=workflow.public_id)


@pytest.fixture
def path(workflow):
    triage, review, approved = steps(workflow)
    return {"triage": triage, "review": review, "approved": approved}


@pytest.fixture
def case(creator, project):
    return create_case(creator, title="Chest pain", project=project.public_id)


@pytest.fixture
def completed(admin, case, path):
    walk_to(admin, case, path["approved"])
    return case


@pytest.fixture
def at_review(admin, case, path):
    walk_to(admin, case, path["review"])
    return case


def complete(case) -> bool:
    case.refresh_from_db()
    return review_status(case).complete


# --- the rule is registered --------------------------------------------------------------


def test_protect_completion_is_registered():
    assert protect_completion in rules.registered_order_rules()


# --- edits refused while cases are complete ----------------------------------------------


def test_adding_a_step_after_the_last_is_refused_while_cases_are_complete(
    admin, workflow, completed
):
    with pytest.raises(Conflict) as error:
        create_tag(admin, name="Archived", category_public_id=workflow.public_id)
    assert error.value.code == "completed_cases"
    assert '1 case completed at "Approved"' in error.value.message
    assert not Tag.objects.filter(name="Archived").exists()
    assert complete(completed)


def test_moving_the_last_step_earlier_is_refused_while_cases_are_complete(admin, path, completed):
    with pytest.raises(Conflict) as error:
        update_tag(admin, path["approved"].public_id, {"position": 0})
    assert error.value.code == "completed_cases"
    path["approved"].refresh_from_db()
    assert path["approved"].position == 2
    assert complete(completed)


def test_moving_another_step_after_the_last_is_refused(admin, path, completed):
    with pytest.raises(Conflict):
        update_tag(admin, path["triage"].public_id, {"position": 9})
    assert complete(completed)


def test_retiring_the_last_step_is_refused_while_cases_are_complete(admin, path, completed):
    with pytest.raises(Conflict) as error:
        update_tag(admin, path["approved"].public_id, {"is_active": False})
    assert error.value.code == "completed_cases"
    path["approved"].refresh_from_db()
    assert path["approved"].is_active


def test_restoring_a_retired_step_after_the_last_is_refused(admin, workflow, path, completed):
    extra = Tag.objects.create(
        category=workflow, name="Archived", position=9, is_active=False, created_by=admin
    )
    with pytest.raises(Conflict):
        update_tag(admin, extra.public_id, {"is_active": True})
    extra.refresh_from_db()
    assert not extra.is_active
    assert complete(completed)


def test_retiring_the_last_step_refused_when_it_would_complete_cases(admin, path, at_review):
    with pytest.raises(Conflict) as error:
        update_tag(admin, path["approved"].public_id, {"is_active": False})
    assert error.value.code == "completed_cases"
    assert "without an Admin's approval" in error.value.message
    assert not complete(at_review)


def test_message_counts_every_completed_case(admin, creator, project, workflow, path):
    for n in range(3):
        walk_to(
            admin, create_case(creator, title=f"c{n}", project=project.public_id), path["approved"]
        )
    with pytest.raises(Conflict) as error:
        create_tag(admin, name="Archived", category_public_id=workflow.public_id)
    assert error.value.message.startswith('3 cases completed at "Approved"')


# --- edits still allowed ---------------------------------------------------------------


def test_adding_a_step_after_the_last_is_fine_with_no_cases_on_it(admin, workflow, at_review):
    tag = create_tag(admin, name="Archived", category_public_id=workflow.public_id)
    assert tag.is_active
    assert not complete(at_review)


def test_reordering_earlier_steps_is_fine_while_cases_are_complete(admin, path, completed):
    update_tag(admin, path["review"].public_id, {"position": 0})
    update_tag(admin, path["triage"].public_id, {"position": 1})
    assert complete(completed)


def test_renaming_and_gating_the_last_step_is_fine(admin, path, completed):
    update_tag(admin, path["approved"].public_id, {"name": "Signed off", "color": "#112233"})
    update_tag(admin, path["review"].public_id, {"requires_admin": True})
    assert complete(completed)


def test_adding_a_step_before_the_last_is_fine(admin, workflow, path, completed):
    update_tag(admin, path["approved"].public_id, {"position": 10})
    create_tag(admin, name="Pharmacy check", category_public_id=workflow.public_id, position=5)
    assert complete(completed)


def test_edit_succeeds_once_the_case_is_reopened(admin, workflow, path, completed):
    walk_to(admin, completed, path["review"])  # walk_to only moves forward from the start
    completed.refresh_from_db()
    assert not complete(completed)
    create_tag(admin, name="Archived", category_public_id=workflow.public_id)
    assert not complete(completed)


def test_categories_that_are_not_workflows_are_not_guarded(admin, creator, case):
    from tagging.services import apply_tag

    labels = create_category(admin, name="Labels", is_exclusive=False)
    last = create_tag(admin, name="Blue", category_public_id=labels.public_id)
    apply_tag(creator, "case", case.public_id, last.public_id)
    create_tag(admin, name="Green", category_public_id=labels.public_id)
    update_tag(admin, last.public_id, {"is_active": False})


# --- helpers ---------------------------------------------------------------------------


def test_cases_on_counts_cases_at_a_step(path, completed):
    assert cases_on(path["approved"]) == 1
    assert cases_on(path["triage"]) == 0
    assert cases_on(None) == 0


@pytest.mark.parametrize(("count", "text"), [(1, "1 case"), (2, "2 cases"), (10, "10 cases")])
def test_plural_cases(count, text):
    assert plural_cases(count) == text


def test_messages_name_the_step(path):
    assert '"Approved"' in would_reopen_message(2, path["approved"])
    assert '"Clinical review"' in would_complete_message(1, path["review"])


def test_rule_ignores_edits_that_keep_the_last_step(admin, workflow, path, completed):
    same = tuple(steps(workflow))
    protect_completion(StepOrderChange(admin, workflow, same, same[1:]))  # no raise


def test_rule_ignores_categories_that_are_not_workflows(admin, path, completed):
    labels = create_category(admin, name="Labels", is_exclusive=False)
    protect_completion(StepOrderChange(admin, labels, (path["approved"],), ()))  # no raise
