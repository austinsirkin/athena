import pytest

from audit.models import Action, AuditEvent
from cases.services import create_case
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from projects import services
from projects.models import Project
from tagging.testing import review_workflow_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin):
    return services.create_project(
        admin, workflow=review_workflow_id(admin), name="Cardiology", description="Heart team"
    )


def test_create_project(project, admin):
    assert project.public_id.startswith("P") and project.version == 1
    assert project.created_by == admin == project.updated_by
    assert AuditEvent.objects.get(entity_public_id=project.public_id).action == Action.CREATED


@pytest.mark.parametrize("role_fixture", ["creator", "reader"])
def test_only_admins_create_or_edit(request, role_fixture, project):
    actor = request.getfixturevalue(role_fixture)
    with pytest.raises(PermissionDenied):
        services.create_project(actor, name="X", workflow="G0000000000")
    with pytest.raises(PermissionDenied):
        services.update_project(actor, project.public_id, {"name": "Y"})


def test_names_unique_case_insensitively(admin, project):
    with pytest.raises(Conflict):
        services.create_project(admin, workflow=review_workflow_id(admin), name="CARDIOLOGY")


@pytest.mark.parametrize("name", ["", "   ", "x" * 121, None])
def test_name_validation(admin, name):
    with pytest.raises(ValidationFailed):
        services.create_project(admin, workflow=review_workflow_id(admin), name=name)


def test_update_bumps_version_and_records_diff(admin, project):
    updated = services.update_project(
        admin, project.public_id, {"name": "Cardio", "is_archived": True}
    )
    assert updated.version == 2 and updated.is_archived
    event = AuditEvent.objects.filter(entity_public_id=project.public_id).latest("id")
    assert event.changes == {
        "name": {"from": "Cardiology", "to": "Cardio"},
        "is_archived": {"from": False, "to": True},
    }


def test_stale_version_is_a_conflict(admin, project):
    with pytest.raises(Conflict):
        services.update_project(admin, project.public_id, {"name": "Z"}, expected_version=7)
    project.refresh_from_db()
    assert project.name == "Cardiology"


@pytest.mark.parametrize(
    "changes", [{"public_id": "P0000000000"}, {"created_by": 1}, {"is_archived": "y"}]
)
def test_invalid_updates(admin, project, changes):
    with pytest.raises(ValidationFailed):
        services.update_project(admin, project.public_id, changes)


def test_no_op_update(admin, project):
    assert services.update_project(admin, project.public_id, {"name": "Cardiology"}).version == 1


def test_membership(admin, project, reader):
    assert services.add_member(admin, project.public_id, reader.public_id) is True
    assert services.add_member(admin, project.public_id, reader.public_id) is False
    assert [p.name for p in services.projects_for_user(reader)] == ["Cardiology"]
    assert list(services.member_public_ids(project)) == [reader.public_id]
    assert services.remove_member(admin, project.public_id, reader.public_id) is True
    assert services.remove_member(admin, project.public_id, reader.public_id) is False
    actions = AuditEvent.objects.filter(entity_public_id=project.public_id).values_list(
        "action", flat=True
    )
    assert {Action.MEMBER_ADDED, Action.MEMBER_REMOVED} <= set(actions)


def test_archived_projects_hidden_by_default(admin, project, reader):
    services.add_member(admin, project.public_id, reader.public_id)
    services.update_project(admin, project.public_id, {"is_archived": True})
    assert services.projects_for_user(reader) == []
    assert len(services.projects_for_user(reader, include_archived=True)) == 1


def test_delete_only_when_empty(admin, project):
    create_case(admin, title="x", project=project.public_id)
    with pytest.raises(Conflict):
        services.delete_project(admin, project.public_id)
    empty = services.create_project(admin, workflow=review_workflow_id(admin), name="Empty")
    services.delete_project(admin, empty.public_id)
    assert not Project.objects.filter(public_id=empty.public_id).exists()
    assert AuditEvent.objects.filter(
        entity_public_id=empty.public_id, action=Action.DELETED
    ).exists()


def test_search_projects(admin, project):
    services.create_project(admin, workflow=review_workflow_id(admin), name="Neurology")
    assert [p.name for p in services.search_projects("olog")] == ["Cardiology", "Neurology"]
    assert [p.name for p in services.search_projects("ne")] == ["Neurology"]
    assert [p.name for p in services.search_projects(project.public_id.lower())] == ["Cardiology"]
    assert len(services.search_projects("")) == 2
    assert services.search_projects("%") == []


def test_get_project_not_found():
    with pytest.raises(NotFound):
        services.get_project("P0000000000")
