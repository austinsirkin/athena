"""edit_project: one atomic save of the project edit form."""

from __future__ import annotations

import pytest

from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from projects.services import create_project, edit_project
from tagging.services import create_tag, tags_for
from tagging.testing import review_workflow_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin):
    return create_project(admin, workflow=review_workflow_id(admin), name="Cardiology")


def test_fields_and_tags(admin, project):
    tag = create_tag(admin, name="Pilot")
    edited = edit_project(admin, project.public_id, {"name": "Cardiac"}, tags=[tag.public_id])
    assert edited.name == "Cardiac"
    assert [t.name for t in tags_for("project", edited)] == ["Pilot"]


def test_tags_only_with_version(admin, project):
    tag = create_tag(admin, name="Pilot")
    edited = edit_project(admin, project.public_id, {}, tags=[tag.public_id], expected_version=1)
    assert edited.version == 2


def test_stale(admin, project):
    with pytest.raises(Conflict) as exc:
        edit_project(admin, project.public_id, {"name": "x"}, expected_version=2)
    assert exc.value.code == "stale_version"


def test_nothing_to_do(admin, project):
    with pytest.raises(ValidationFailed):
        edit_project(admin, project.public_id, {})


def test_rolls_back(admin, project):
    with pytest.raises(NotFound):
        edit_project(admin, project.public_id, {"name": "New"}, tags=["TAAAAAAAAAA"])
    project.refresh_from_db()
    assert project.name == "Cardiology"


def test_creator_refused(creator, project):
    with pytest.raises(PermissionDenied):
        edit_project(creator, project.public_id, {"name": "x"})
