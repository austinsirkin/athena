"""Project endpoints: list, detail, Admin edits, membership, history."""

from __future__ import annotations

import pytest

from cases.services import create_case
from projects.models import Project
from projects.services import add_member, create_project
from tagging.services import create_tag
from tagging.testing import review_workflow_id

from .conftest import API

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin):
    return create_project(
        admin, workflow=review_workflow_id(admin), name="Cardiology", description="Heart"
    )


def url(project_or_id, suffix: str = "") -> str:
    public_id = getattr(project_or_id, "public_id", project_or_id)
    return f"{API}/projects/{public_id}{suffix}"


def test_everyone_lists_projects_alphabetically(as_reader, admin):
    for name in ("Oncology", "Cardiology", "Neurology"):
        create_project(admin, workflow=review_workflow_id(admin), name=name)
    names = [p["name"] for p in as_reader.get(f"{API}/projects").json()["results"]]
    assert names == ["Cardiology", "Neurology", "Oncology"]


def test_archived_projects_hidden_unless_asked(as_admin, project):
    as_admin.patch(url(project), {"is_archived": True, "expected_version": 1})
    assert as_admin.get(f"{API}/projects").json()["results"] == []
    shown = as_admin.get(f"{API}/projects", {"include_archived": "true"}).json()["results"]
    assert [p["id"] for p in shown] == [project.public_id]


def test_search_projects_by_fragment(as_reader, admin, project):
    create_project(admin, workflow=review_workflow_id(admin), name="Oncology")
    found = as_reader.get(f"{API}/projects", {"q": "ardio"}).json()["results"]
    assert [p["id"] for p in found] == [project.public_id]


def test_mine_lists_only_my_projects(as_reader, admin, reader, project):
    create_project(admin, workflow=review_workflow_id(admin), name="Other")
    add_member(admin, project.public_id, reader.public_id)
    found = as_reader.get(f"{API}/projects", {"mine": "true"}).json()["results"]
    assert [p["id"] for p in found] == [project.public_id]


def test_admin_creates_project(as_admin, workflow):
    response = as_admin.post(
        f"{API}/projects",
        {"name": "Renal", "description": "Kidneys", "workflow": workflow.public_id},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["id"].startswith("P") and body["name"] == "Renal"
    assert body["workflow"] == {"id": workflow.public_id, "name": "Review"}
    assert body["members"] == [] and body["version"] == 1


@pytest.mark.parametrize("client_fixture", ["as_reader", "as_creator"])
def test_only_admins_create_projects(request, client_fixture, workflow):
    response = request.getfixturevalue(client_fixture).post(
        f"{API}/projects", {"name": "X", "workflow": workflow.public_id}
    )
    assert response.status_code == 403
    assert not Project.objects.exists()


def test_duplicate_project_name_conflicts(as_admin, project, workflow):
    response = as_admin.post(
        f"{API}/projects", {"name": "cardiology", "workflow": workflow.public_id}
    )
    assert response.status_code == 409


def test_project_detail_includes_members(as_reader, admin, reader, project):
    add_member(admin, project.public_id, reader.public_id)
    body = as_reader.get(url(project)).json()
    assert body["members"] == [{"id": reader.public_id, "name": reader.display_name}]


def test_admin_edits_project_fields_and_tags(as_admin, admin, project):
    tag = create_tag(admin, name="Pilot")
    response = as_admin.patch(
        url(project),
        {"name": "Cardiac", "description": "New", "tags": [tag.public_id], "expected_version": 1},
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["name"], body["description"]) == ("Cardiac", "New")
    assert [t["name"] for t in body["tags"]] == ["Pilot"]


def test_project_stale_edit_conflicts(as_admin, project):
    as_admin.patch(url(project), {"name": "A", "expected_version": 1})
    response = as_admin.patch(url(project), {"name": "B", "expected_version": 1})
    assert response.status_code == 409
    assert response.json()["code"] == "stale_version"


def test_creator_cannot_edit_project(as_creator, project):
    assert as_creator.patch(url(project), {"name": "X"}).status_code == 403


def test_delete_empty_project(as_admin, project):
    assert as_admin.delete(url(project)).status_code == 204
    assert as_admin.get(url(project)).status_code == 404


def test_project_with_cases_cannot_be_deleted(as_admin, creator, project):
    create_case(creator, title="x", project=project.public_id)
    response = as_admin.delete(url(project))
    assert response.status_code == 409
    assert response.json()["code"] == "has_cases"


def test_membership_add_and_remove(as_admin, reader, project):
    member_url = url(project, f"/members/{reader.public_id}")
    assert as_admin.post(member_url).json() == {"changed": True}
    assert as_admin.post(member_url).json() == {"changed": False}
    assert as_admin.delete(member_url).json() == {"changed": True}
    assert as_admin.delete(member_url).json() == {"changed": False}


def test_membership_is_admin_only(as_creator, reader, project):
    response = as_creator.post(url(project, f"/members/{reader.public_id}"))
    assert response.status_code == 403


def test_membership_with_unknown_user_is_404(as_admin, project):
    assert as_admin.post(url(project, "/members/UAAAAAAAAAA")).status_code == 404


def test_project_history(as_reader, as_admin, project):
    as_admin.patch(url(project), {"name": "Renamed", "expected_version": 1})
    actions = [e["action"] for e in as_reader.get(url(project, "/history")).json()["results"]]
    assert actions == ["updated", "created"]


def test_project_update_without_expected_version_is_refused(as_admin, project):
    response = as_admin.patch(url(project), {"name": "Blind write"})
    assert response.status_code == 400
    assert "expected_version" in response.json()["field_errors"]
