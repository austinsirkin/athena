"""The starter review workflow a fresh installation gets."""

from __future__ import annotations

import pytest

from accounts.services.registration import register_user
from projects.services import create_project
from projects.starter import (
    STARTER_NAME,
    create_starter_workflow,
    ensure_workflow,
    existing_workflow,
    free_name,
)
from projects.workflows import is_workflow, steps
from tagging.models import Tag, TagCategory
from tagging.services import create_category, create_tag, update_tag
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db
STRONG = "a-long-and-unusual-passphrase-9"


def sign_up(n: int):
    return register_user(email=f"u{n}@example.org", password=STRONG, display_name=f"User {n}")


def step_names(category) -> list[str]:
    return [t.name for t in steps(category)]


def test_first_sign_up_gets_the_starter_workflow():
    admin = sign_up(1)
    workflow = TagCategory.objects.get(name=STARTER_NAME)
    assert is_workflow(workflow)
    assert step_names(workflow) == ["Triage", "Clinical review", "Approved"]
    assert workflow.created_by == admin
    assert not workflow.applies_to_users and not workflow.applies_to_projects


def test_later_sign_ups_add_nothing():
    sign_up(1)
    sign_up(2)
    assert TagCategory.objects.count() == 1
    assert Tag.objects.count() == 3


def test_starter_workflow_is_ready_for_a_project():
    admin = sign_up(1)
    workflow = TagCategory.objects.get(name=STARTER_NAME)
    project = create_project(admin, name="Cardiology", workflow=workflow.public_id)
    assert project.workflow == workflow


def test_ensure_workflow_keeps_an_existing_one(admin):
    mine = new_workflow(admin, name="Pharmacy", steps=("Check", "Done"))
    assert ensure_workflow(admin) == mine
    assert TagCategory.objects.count() == 1


def test_ensure_workflow_creates_the_starter_when_none_exists(admin):
    created = ensure_workflow(admin)
    assert created.name == STARTER_NAME
    assert ensure_workflow(admin) == created


def test_existing_workflow_ignores_categories_that_cannot_be_workflows(admin):
    labels = create_category(admin, name="Labels", is_exclusive=False)
    create_tag(admin, name="Blue", category_public_id=labels.public_id)
    empty = create_category(admin, name="Empty", is_exclusive=True)
    retired = create_category(admin, name="Retired", is_exclusive=True)
    old = create_tag(admin, name="Old", category_public_id=retired.public_id)
    update_tag(admin, old.public_id, {"is_active": False})
    assert existing_workflow() is None
    assert empty is not None


def test_free_name_avoids_taken_names(admin):
    assert free_name() == "Review"
    create_category(admin, name="review")
    create_category(admin, name="Review 2")
    assert free_name() == "Review 3"


def test_starter_takes_a_free_name_when_review_is_taken(admin):
    create_category(admin, name="Review")  # a plain label category, not a workflow
    created = create_starter_workflow(admin)
    assert created.name == "Review 2"


def test_starter_needs_an_admin(creator):
    from core.exceptions import PermissionDenied

    with pytest.raises(PermissionDenied):
        create_starter_workflow(creator)
    assert not TagCategory.objects.exists()
