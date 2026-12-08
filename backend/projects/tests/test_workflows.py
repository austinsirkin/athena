"""Every project runs on a review workflow: choosing, changing and protecting it."""

from __future__ import annotations

import importlib

import pytest

from audit.models import Action, AuditEvent
from core.exceptions import Conflict, ValidationFailed
from projects import services
from projects.workflows import is_used_by_projects, is_workflow, resolve_workflow, steps
from tagging import services as tags
from tagging.models import Tag, TagCategory
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin, workflow):
    return services.create_project(admin, name="Cardiology", workflow=workflow.public_id)


def field_error(excinfo) -> str:
    return excinfo.value.field_errors["workflow"][0]


# --- choosing a workflow ------------------------------------------------------------------


def test_project_records_its_workflow(project, workflow):
    assert project.workflow == workflow
    created = AuditEvent.objects.get(entity_public_id=project.public_id, action=Action.CREATED)
    assert created.changes["workflow"] == {"from": None, "to": workflow.public_id}


@pytest.mark.parametrize("raw", [None, "", "   ", 42, ["G"], "not-an-id", "P0000000000"])
def test_malformed_or_missing_workflow_is_a_field_error(admin, raw):
    with pytest.raises(ValidationFailed) as excinfo:
        services.create_project(admin, name="X", workflow=raw)
    assert "workflow" in excinfo.value.field_errors


def test_unknown_workflow_is_a_field_error_not_a_404(admin):
    with pytest.raises(ValidationFailed) as excinfo:
        services.create_project(admin, name="X", workflow="G0000000000")
    assert field_error(excinfo) == "No such review workflow."


@pytest.mark.parametrize(
    "flags",
    [
        {"is_exclusive": False},
        {"is_exclusive": True, "applies_to_cases": False},
    ],
)
def test_category_must_be_exclusive_and_for_cases(admin, flags):
    category = tags.create_category(admin, name="Labels", **flags)
    tags.create_tag(admin, name="A", category_public_id=category.public_id)
    assert not is_workflow(category)
    with pytest.raises(ValidationFailed) as excinfo:
        services.create_project(admin, name="X", workflow=category.public_id)
    assert "exclusive" in field_error(excinfo)


def test_workflow_needs_an_active_step(admin):
    empty = tags.create_category(admin, name="Empty", is_exclusive=True)
    with pytest.raises(ValidationFailed) as excinfo:
        resolve_workflow(empty.public_id)
    assert "no active steps" in field_error(excinfo)
    step = tags.create_tag(admin, name="Only", category_public_id=empty.public_id)
    tags.update_tag(admin, step.public_id, {"is_active": False})
    with pytest.raises(ValidationFailed):
        resolve_workflow(empty.public_id)


def test_nothing_is_saved_when_the_workflow_is_refused(admin):
    with pytest.raises(ValidationFailed):
        services.create_project(admin, name="X", workflow="G0000000000")
    assert not services.Project.objects.exists()


def test_steps_are_in_board_order(admin):
    category = new_workflow(admin, name="Flow", steps=("B", "A"))
    tags.create_tag(admin, name="C", category_public_id=category.public_id, position=0)
    assert [s.name for s in steps(category)] == ["B", "C", "A"]


# --- changing it --------------------------------------------------------------------------


def test_admin_changes_the_workflow_with_history(admin, project, workflow):
    other = new_workflow(admin, name="Second opinion", steps=("Requested", "Given"))
    changed = services.update_project(admin, project.public_id, {"workflow": other.public_id})
    assert changed.workflow == other and changed.version == 2
    event = AuditEvent.objects.filter(action=Action.UPDATED).latest("pk")
    assert event.changes["workflow"] == {"from": workflow.public_id, "to": other.public_id}


def test_changing_to_an_invalid_workflow_changes_nothing(admin, project, workflow):
    with pytest.raises(ValidationFailed):
        services.update_project(admin, project.public_id, {"workflow": "G0000000000"})
    project.refresh_from_db()
    assert project.workflow == workflow and project.version == 1


def test_same_workflow_is_not_a_change(admin, project, workflow):
    same = services.update_project(admin, project.public_id, {"workflow": workflow.public_id})
    assert same.version == 1


# --- protecting it ------------------------------------------------------------------------


@pytest.mark.parametrize("change", [{"is_exclusive": False}, {"applies_to_cases": False}])
def test_workflow_in_use_must_stay_a_workflow(admin, project, workflow, change):
    with pytest.raises(Conflict) as excinfo:
        tags.update_category(admin, workflow.public_id, change)
    assert excinfo.value.code == "workflow_in_use"
    workflow.refresh_from_db()
    assert is_workflow(workflow)


def test_unused_workflow_can_become_a_plain_category(admin, workflow):
    assert not is_used_by_projects(workflow)
    changed = tags.update_category(admin, workflow.public_id, {"is_exclusive": False})
    assert not changed.is_exclusive


def test_renaming_a_workflow_in_use_is_fine(admin, project, workflow):
    assert tags.update_category(admin, workflow.public_id, {"name": "Clinical"}).name == "Clinical"


def test_last_active_step_of_a_used_workflow_cannot_be_retired(admin, project, workflow):
    first, second, last = steps(workflow)
    tags.update_tag(admin, first.public_id, {"is_active": False})
    tags.update_tag(admin, second.public_id, {"is_active": False})
    with pytest.raises(Conflict) as excinfo:
        tags.update_tag(admin, last.public_id, {"is_active": False})
    assert excinfo.value.code == "last_step"
    last.refresh_from_db()
    assert last.is_active


def test_last_step_of_an_unused_workflow_can_be_retired(admin):
    category = new_workflow(admin, name="Lonely", steps=("Only",))
    (only,) = steps(category)
    assert not tags.update_tag(admin, only.public_id, {"is_active": False}).is_active


def test_a_used_workflow_cannot_be_deleted_from_under_a_project(admin, project, workflow):
    from django.db.models import ProtectedError

    Tag.objects.filter(category=workflow).delete()
    with pytest.raises(ProtectedError):
        workflow.delete()


# --- the data migration for existing projects ------------------------------------------


@pytest.fixture
def migration():
    return importlib.import_module("projects.migrations.0003_assign_workflows")


def test_migration_reuses_the_first_existing_workflow(admin, migration):
    tags.create_category(admin, name="Plain")  # not exclusive: skipped
    empty = tags.create_category(admin, name="Aaa empty", is_exclusive=True)  # no steps
    chosen = new_workflow(admin, name="Zed review")
    assert empty != chosen
    assert migration.existing_workflow(TagCategory, Tag) == chosen


def test_migration_creates_a_default_workflow_when_none_exists(admin, migration):
    tags.create_category(admin, name="Review")  # name taken by a plain category
    assert migration.existing_workflow(TagCategory, Tag) is None
    created = migration.create_default(TagCategory, Tag, admin)
    assert created.name == "Review 2" and is_workflow(created)
    assert [s.name for s in steps(created)] == ["Triage", "Clinical review", "Approved"]
    resolve_workflow(created.public_id)  # a valid workflow for projects
