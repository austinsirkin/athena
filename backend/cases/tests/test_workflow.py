"""Moving a case between review steps (the board's drag and drop)."""

from __future__ import annotations

import pytest

from audit.models import Action, AuditEvent
from cases.models import CaseTag
from cases.services import create_case
from cases.workflow import current_step, move_case_to_step
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from projects.services import create_project, update_project
from projects.workflows import steps
from tagging import services as tags
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin, workflow):
    return create_project(admin, name="Cardiology", workflow=workflow.public_id)


@pytest.fixture
def triage(workflow):
    return steps(workflow)[0]


@pytest.fixture
def review(workflow):
    return steps(workflow)[1]


@pytest.fixture
def case(creator, project, triage):
    return create_case(
        creator, title="Chest pain", project=project.public_id, tags=[triage.public_id]
    )


def move(actor, case, step, version=None):
    return move_case_to_step(
        actor, case.public_id, step.public_id, expected_version=version or case.version
    )


def test_creator_moves_a_case_to_another_step(creator, case, triage, review):
    moved = move(creator, case, review)
    assert current_step(moved) == review
    assert moved.version == case.version + 1 and moved.updated_by == creator
    assert CaseTag.objects.filter(entity=case, tag__category=review.category).count() == 1


def test_history_records_both_halves_of_the_move(creator, case, triage, review):
    moved = move(creator, case, review)
    events = AuditEvent.objects.filter(
        entity_public_id=case.public_id, entity_version=moved.version
    )
    assert {(e.action, e.changes["name"]) for e in events} == {
        (Action.UNTAGGED, "Triage"),
        (Action.TAGGED, "Clinical review"),
    }


def test_free_tags_survive_a_move(creator, case, review):
    urgent = tags.create_tag(creator, name="Urgent")
    tags.apply_tag(creator, "case", case.public_id, urgent.public_id)
    case.refresh_from_db()
    move(creator, case, review)
    assert CaseTag.objects.filter(entity=case, tag=urgent).exists()


def test_case_without_a_step_can_be_moved_in(creator, project, triage):
    case = create_case(creator, title="New", project=project.public_id)
    assert current_step(case) is None
    assert current_step(move(creator, case, triage)) == triage


def test_moving_to_the_current_step_changes_nothing(creator, case, triage):
    same = move(creator, case, triage)
    assert same.version == case.version
    assert not AuditEvent.objects.filter(entity_version=case.version + 1).exists()


def test_admin_may_move(admin, case, review):
    assert current_step(move(admin, case, review)) == review


def test_reader_may_not_move(reader, case, review):
    with pytest.raises(PermissionDenied):
        move(reader, case, review)
    assert current_step(case).name == "Triage"


def test_stale_version_is_refused(creator, case, review):
    with pytest.raises(Conflict) as excinfo:
        move(creator, case, review, version=case.version + 5)
    assert excinfo.value.code == "stale_version"
    case.refresh_from_db()
    assert current_step(case).name == "Triage"


@pytest.mark.parametrize("version", [None, 0, -1, True, "1", 1.0])
def test_expected_version_is_required_and_whole(creator, case, review, version):
    with pytest.raises(ValidationFailed) as excinfo:
        move_case_to_step(creator, case.public_id, review.public_id, expected_version=version)
    assert "expected_version" in excinfo.value.field_errors


def test_case_must_be_in_a_project(creator, review):
    loose = create_case(creator, title="Loose")
    with pytest.raises(ValidationFailed) as excinfo:
        move(creator, loose, review)
    assert "project first" in excinfo.value.field_errors["step"][0]


def test_archived_project_is_refused(admin, creator, case, project, review):
    update_project(admin, project.public_id, {"is_archived": True})
    with pytest.raises(ValidationFailed) as excinfo:
        move(creator, case, review)
    assert "archived" in excinfo.value.field_errors["step"][0]


def test_step_must_belong_to_the_projects_workflow(admin, creator, case):
    other = new_workflow(admin, name="Other", steps=("Elsewhere",))
    with pytest.raises(ValidationFailed) as excinfo:
        move(creator, case, steps(other)[0])
    assert "not part of" in excinfo.value.field_errors["step"][0]


def test_plain_tag_is_not_a_step(creator, case):
    urgent = tags.create_tag(creator, name="Urgent")
    with pytest.raises(ValidationFailed):
        move(creator, case, urgent)


def test_retired_step_is_refused(admin, creator, case, review):
    tags.update_tag(admin, review.public_id, {"is_active": False})
    review.refresh_from_db()
    with pytest.raises(ValidationFailed) as excinfo:
        move(creator, case, review)
    assert "retired" in excinfo.value.field_errors["step"][0]


def test_restricted_workflow_is_admin_only(admin, creator):
    locked = new_workflow(admin, name="Sign-off", steps=("Draft", "Signed"), restricted=True)
    project = create_project(admin, name="Locked", workflow=locked.public_id)
    draft, signed = steps(locked)
    case = create_case(admin, title="C", project=project.public_id, tags=[draft.public_id])
    with pytest.raises(PermissionDenied):
        move(creator, case, signed)
    assert current_step(move(admin, case, signed)) == signed


@pytest.mark.parametrize(
    ("case_id", "step_id"), [("C0000000000", None), (None, "T0000000000"), ("bad", None)]
)
def test_unknown_ids_are_not_found(creator, case, review, case_id, step_id):
    with pytest.raises(NotFound):
        move_case_to_step(
            creator,
            case_id or case.public_id,
            step_id or review.public_id,
            expected_version=case.version,
        )


def test_moving_after_the_project_changes_workflow(admin, creator, case, project):
    other = new_workflow(admin, name="Second opinion", steps=("Requested", "Given"))
    update_project(admin, project.public_id, {"workflow": other.public_id})
    case.refresh_from_db()
    assert current_step(case) is None  # the old step belongs to the old workflow
    requested = steps(other)[0]
    assert current_step(move(creator, case, requested)) == requested
