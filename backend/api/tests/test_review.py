"""The review order over HTTP: case status, skipping, approval, reopening."""

from __future__ import annotations

import pytest

from cases.services import create_case
from projects.services import create_project
from projects.workflows import steps

from .conftest import API

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin, workflow):
    return create_project(admin, name="Cardiology", workflow=workflow.public_id)


@pytest.fixture
def path(workflow):
    return dict(zip(("triage", "review", "approved"), steps(workflow), strict=True))


@pytest.fixture
def case(creator, project, path):
    return create_case(
        creator, title="Chest pain", project=project.public_id, tags=[path["triage"].public_id]
    )


def move(client, case_id, step):
    version = client.get(f"{API}/cases/{case_id}").json()["version"]
    return client.post(
        f"{API}/cases/{case_id}/step", {"step": step.public_id, "expected_version": version}
    )


def review_of(client, case_id):
    return client.get(f"{API}/cases/{case_id}").json()["review"]


def test_case_page_shows_its_step_and_what_comes_next(as_creator, case, workflow):
    review = review_of(as_creator, case.public_id)
    assert review["workflow"] == {"id": workflow.public_id, "name": "Review"}
    assert review["step"]["name"] == "Triage"
    assert review["next_step"]["name"] == "Clinical review"
    assert review["complete"] is False and review["next_needs_admin"] is False
    assert review["can_advance"] is True


def test_reader_sees_status_but_cannot_advance(as_reader, case):
    review = review_of(as_reader, case.public_id)
    assert review["step"]["name"] == "Triage" and review["can_advance"] is False


def test_approval_step_needs_an_admin(as_creator, as_admin, case, path):
    assert move(as_creator, case.public_id, path["review"]).status_code == 200
    review = review_of(as_creator, case.public_id)
    assert review["next_needs_admin"] is True and review["can_advance"] is False
    assert review_of(as_admin, case.public_id)["can_advance"] is True
    refused = move(as_creator, case.public_id, path["approved"])
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert move(as_admin, case.public_id, path["approved"]).status_code == 200
    done = review_of(as_creator, case.public_id)
    assert done["complete"] is True and done["next_step"] is None and done["can_advance"] is False


def test_skipping_review_is_a_400_on_step(as_admin, case, path):
    response = move(as_admin, case.public_id, path["approved"])
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "review_order"
    assert '"Clinical review"' in body["field_errors"]["step"][0]


def test_skipping_through_the_tag_api_is_refused(as_admin, case, path):
    response = as_admin.post(
        f"{API}/cases/{case.public_id}/tags", {"tag": path["approved"].public_id}
    )
    assert response.status_code == 400 and response.json()["code"] == "review_order"


def test_creating_a_case_past_the_first_step_is_refused(as_admin, project, path):
    response = as_admin.post(
        f"{API}/cases",
        {"title": "x", "project": project.public_id, "tags": [path["review"].public_id]},
    )
    assert response.status_code == 400
    assert response.json()["field_errors"]["tags"]


def test_creator_cannot_reopen_an_approved_case(as_creator, as_admin, case, path):
    move(as_creator, case.public_id, path["review"])
    move(as_admin, case.public_id, path["approved"])
    assert move(as_creator, case.public_id, path["triage"]).status_code == 403
    removed = as_creator.delete(f"{API}/cases/{case.public_id}/tags/{path['approved'].public_id}")
    assert removed.status_code == 403
    assert move(as_admin, case.public_id, path["triage"]).status_code == 200


def test_case_in_no_project_has_no_review(as_creator, creator):
    loose = create_case(creator, title="Loose")
    assert review_of(as_creator, loose.public_id) is None


def test_admin_marks_a_step_as_needing_an_admin(as_admin, as_creator, as_reader, case, path):
    url = f"{API}/tags/{path['review'].public_id}"
    assert as_creator.patch(url, {"requires_admin": True}).status_code == 403
    response = as_admin.patch(url, {"requires_admin": True})
    assert response.status_code == 200 and response.json()["requires_admin"] is True
    assert review_of(as_creator, case.public_id)["next_needs_admin"] is True
    assert move(as_creator, case.public_id, path["review"]).status_code == 403
    as_admin.patch(url, {"requires_admin": False})
    assert move(as_creator, case.public_id, path["review"]).status_code == 200
    listed = as_reader.get(f"{API}/tag-categories").json()["results"]
    steps_out = next(c for c in listed if c["id"] == path["review"].category.public_id)["tags"]
    assert {t["name"]: t["requires_admin"] for t in steps_out}["Clinical review"] is False


def test_new_step_can_need_an_admin(as_admin, workflow):
    response = as_admin.post(
        f"{API}/tags",
        {"name": "Pharmacist sign-off", "category": workflow.public_id, "requires_admin": True},
    )
    assert response.status_code == 201 and response.json()["requires_admin"] is True


def test_only_admins_add_steps_to_a_workflow(as_creator, workflow):
    response = as_creator.post(f"{API}/tags", {"name": "Shortcut", "category": workflow.public_id})
    assert response.status_code == 403
    assert as_creator.post(f"{API}/tags", {"name": "Free label"}).status_code == 201
