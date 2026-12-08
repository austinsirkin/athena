"""The review order: no skipping steps, approval and reopening are an Admin's."""

from __future__ import annotations

import pytest

from cases.review import (
    APPROVE_DENIED,
    REOPEN_DENIED,
    active_steps,
    enforce_review_order,
    final_step,
    is_complete,
    needs_admin,
    review_status,
    skipped_steps,
)
from cases.services import create_case
from cases.testing import walk_to
from cases.workflow import current_step, move_case_to_step
from core.exceptions import PermissionDenied, ValidationFailed
from projects.services import create_project
from projects.workflows import steps
from tagging import rules
from tagging import services as tags
from tagging.services import create_category, create_tag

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


def move(actor, case, step):
    case.refresh_from_db()
    return move_case_to_step(actor, case.public_id, step.public_id, expected_version=case.version)


def step_of(case):
    case.refresh_from_db()
    return current_step(case)


# --- starting -----------------------------------------------------------------------------


def test_new_case_may_start_at_the_first_step(creator, project, path):
    case = create_case(
        creator, title="x", project=project.public_id, tags=[path["triage"].public_id]
    )
    assert step_of(case) == path["triage"]


@pytest.mark.parametrize("name", ["review", "approved"])
def test_new_case_cannot_start_past_the_first_step(admin, project, path, name):
    with pytest.raises(ValidationFailed) as error:
        create_case(admin, title="x", project=project.public_id, tags=[path[name].public_id])
    assert error.value.code == "review_order"
    assert "tags" in error.value.field_errors


# --- moving forward -------------------------------------------------------------------------


def test_case_moves_forward_one_step_at_a_time(creator, case, path):
    move(creator, case, path["triage"])
    move(creator, case, path["review"])
    assert step_of(case) == path["review"]


def test_skipping_a_step_on_the_board_is_refused(creator, case, path):
    move(creator, case, path["triage"])
    with pytest.raises(ValidationFailed) as error:
        move(creator, case, path["approved"])
    assert error.value.code == "review_order"
    assert '"Clinical review"' in error.value.field_errors["step"][0]
    assert step_of(case) == path["triage"]


def test_moving_in_without_a_step_must_start_at_the_first(creator, case, path):
    with pytest.raises(ValidationFailed):
        move(creator, case, path["review"])
    assert step_of(case) is None


def test_admins_cannot_skip_either(admin, case, path):
    move(admin, case, path["triage"])
    with pytest.raises(ValidationFailed):
        move(admin, case, path["approved"])


def test_skipping_through_the_tag_api_is_refused(creator, case, path):
    tags.apply_tag(creator, "case", case.public_id, path["triage"].public_id)
    with pytest.raises(ValidationFailed):
        tags.apply_tag(creator, "case", case.public_id, path["approved"].public_id)
    assert step_of(case) == path["triage"]


def test_skipping_through_the_tag_picker_is_refused(creator, case, path):
    urgent = tags.create_tag(creator, name="Urgent")
    tags.set_tags(creator, "case", case.public_id, [path["triage"].public_id])
    with pytest.raises(ValidationFailed):
        tags.set_tags(
            creator, "case", case.public_id, [path["approved"].public_id, urgent.public_id]
        )
    assert step_of(case) == path["triage"]
    assert [t.name for t in tags.tags_for("case", case)] == ["Triage"]  # nothing half-applied


def test_a_retired_step_is_not_required(admin, creator, case, path):
    tags.update_tag(admin, path["review"].public_id, {"is_active": False})
    move(creator, case, path["triage"])
    move(admin, case, path["approved"])
    assert step_of(case) == path["approved"]


# --- approval --------------------------------------------------------------------------------


def test_creator_cannot_approve(creator, case, path):
    walk_to(creator, case, path["review"])
    with pytest.raises(PermissionDenied) as error:
        move(creator, case, path["approved"])
    assert error.value.message == APPROVE_DENIED
    assert step_of(case) == path["review"]


def test_creator_cannot_approve_through_the_tag_picker(creator, case, path):
    walk_to(creator, case, path["review"])
    with pytest.raises(PermissionDenied):
        tags.set_tags(creator, "case", case.public_id, [path["approved"].public_id])


def test_admin_approves_from_the_step_before(admin, creator, case, path):
    walk_to(creator, case, path["review"])
    move(admin, case, path["approved"])
    assert step_of(case) == path["approved"]


def test_one_step_workflow_needs_an_admin_to_complete(admin, creator):
    single = create_category(admin, name="Sign-off", is_exclusive=True)
    done = create_tag(admin, name="Done", category_public_id=single.public_id)
    case = create_case(creator, title="x")
    with pytest.raises(PermissionDenied):
        tags.apply_tag(creator, "case", case.public_id, done.public_id)
    assert tags.apply_tag(admin, "case", case.public_id, done.public_id)


# --- sending back and reopening -------------------------------------------------------------


def test_creator_may_send_a_case_back(creator, case, path):
    walk_to(creator, case, path["review"])
    move(creator, case, path["triage"])
    assert step_of(case) == path["triage"]


def test_creator_may_clear_a_step_before_approval(creator, case, path):
    walk_to(creator, case, path["review"])
    assert tags.remove_tag(creator, "case", case.public_id, path["review"].public_id)


@pytest.fixture
def approved_case(admin, case, path):
    walk_to(admin, case, path["approved"])
    return case


def test_creator_cannot_reopen_on_the_board(creator, approved_case, path):
    with pytest.raises(PermissionDenied) as error:
        move(creator, approved_case, path["review"])
    assert error.value.message == REOPEN_DENIED


def test_creator_cannot_reopen_by_removing_the_step(creator, approved_case, path):
    with pytest.raises(PermissionDenied):
        tags.remove_tag(creator, "case", approved_case.public_id, path["approved"].public_id)
    with pytest.raises(PermissionDenied):
        tags.set_tags(creator, "case", approved_case.public_id, [])
    assert step_of(approved_case) == path["approved"]


def test_admin_may_reopen(admin, approved_case, path):
    move(admin, approved_case, path["triage"])
    assert step_of(approved_case) == path["triage"]


def test_free_tags_on_an_approved_case_stay_editable(creator, approved_case, path):
    urgent = tags.create_tag(creator, name="Urgent")
    tags.apply_tag(creator, "case", approved_case.public_id, urgent.public_id)
    tags.remove_tag(creator, "case", approved_case.public_id, urgent.public_id)
    assert step_of(approved_case) == path["approved"]


# --- scope -----------------------------------------------------------------------------------


def test_exclusive_categories_on_users_are_not_review_workflows(admin, creator):
    shifts = create_category(
        admin, name="Shift", is_exclusive=True, applies_to_cases=False, applies_to_users=True
    )
    early, late = (
        create_tag(admin, name=n, category_public_id=shifts.public_id, position=i)
        for i, n in enumerate(("Early", "Late"))
    )
    assert tags.apply_tag(admin, "user", creator.public_id, late.public_id)
    assert tags.apply_tag(admin, "user", creator.public_id, early.public_id)


def test_rule_is_registered_once():
    assert rules.registered().count(enforce_review_order) == 1
    rules.register(enforce_review_order)
    assert rules.registered().count(enforce_review_order) == 1


def test_unregistered_rules_do_not_run(creator, case, path):
    rules.unregister(enforce_review_order)
    try:
        tags.apply_tag(creator, "case", case.public_id, path["approved"].public_id)
    finally:
        rules.register(enforce_review_order)
    assert step_of(case) == path["approved"]


def test_a_rule_can_refuse_any_step_change(creator, case, path):
    def no_changes(change):
        raise ValidationFailed.for_field(change.field, "Frozen.")

    rules.register(no_changes)
    try:
        with pytest.raises(ValidationFailed):
            move(creator, case, path["triage"])
    finally:
        rules.unregister(no_changes)
    assert step_of(case) is None


# --- helpers ---------------------------------------------------------------------------------


def test_skipped_steps(path):
    order = [path["triage"], path["review"], path["approved"]]
    assert skipped_steps(order, None, path["triage"]) == []
    assert skipped_steps(order, None, path["approved"]) == [path["triage"], path["review"]]
    assert skipped_steps(order, path["triage"], path["review"]) == []
    assert skipped_steps(order, path["approved"], path["triage"]) == []


def test_final_step_and_completion(workflow, path):
    assert final_step([]) is None
    assert final_step(active_steps(workflow)) == path["approved"]
    assert is_complete(path["approved"], workflow)
    assert not is_complete(path["review"], workflow)
    assert not is_complete(None, workflow)


# --- steps Admins mark as needing an Admin ---------------------------------------------------


def gate(admin, step, on=True):
    return tags.update_tag(admin, step.public_id, {"requires_admin": on})


def test_creator_cannot_enter_a_step_that_needs_an_admin(admin, creator, case, path):
    gate(admin, path["review"])
    move(creator, case, path["triage"])
    with pytest.raises(PermissionDenied) as error:
        move(creator, case, path["review"])
    assert error.value.message == 'Only an Admin can move a case to "Clinical review".'
    move(admin, case, path["review"])
    assert step_of(case) == path["review"]


def test_the_setting_can_be_changed_at_any_time(admin, creator, case, path):
    gate(admin, path["triage"])
    with pytest.raises(PermissionDenied):
        move(creator, case, path["triage"])
    gate(admin, path["triage"], on=False)
    move(creator, case, path["triage"])
    assert step_of(case) == path["triage"]


def test_leaving_a_gated_step_needs_no_admin(admin, creator, case, path):
    gate(admin, path["triage"])
    move(admin, case, path["triage"])
    move(creator, case, path["review"])
    assert step_of(case) == path["review"]


def test_the_last_step_needs_an_admin_even_when_not_marked(admin, creator, case, path):
    gate(admin, path["approved"], on=False)
    walk_to(creator, case, path["review"])
    with pytest.raises(PermissionDenied):
        move(creator, case, path["approved"])


def test_status_says_when_the_next_step_needs_an_admin(admin, creator, case, path):
    gate(admin, path["review"])
    move(creator, case, path["triage"])
    case.refresh_from_db()
    status = review_status(case)
    assert status.next_step == path["review"] and status.next_needs_admin


def test_only_admins_create_or_change_gated_steps(admin, creator, workflow, path):
    loose = create_category(admin, name="Loose", is_exclusive=True)
    with pytest.raises(PermissionDenied):
        tags.create_tag(
            creator, name="Sign", category_public_id=loose.public_id, requires_admin=True
        )
    made = tags.create_tag(
        admin, name="Sign", category_public_id=loose.public_id, requires_admin=True
    )
    assert made.requires_admin
    with pytest.raises(PermissionDenied):
        tags.update_tag(creator, path["triage"].public_id, {"requires_admin": True})
    with pytest.raises(ValidationFailed):
        tags.update_tag(admin, path["triage"].public_id, {"requires_admin": "yes"})


def test_needs_admin(path):
    assert needs_admin(path["approved"], path["approved"])
    assert not needs_admin(path["review"], path["approved"])
    assert not needs_admin(None, path["approved"])
