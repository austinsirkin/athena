"""Over HTTP: a fresh installation's starter workflow, and workflow edits that
would reopen completed cases (409 ``completed_cases``)."""

from __future__ import annotations

import pytest

from cases.services import create_case
from cases.testing import walk_to
from projects.services import create_project
from projects.workflows import steps

from .conftest import API

pytestmark = pytest.mark.django_db
STRONG = "a-long-and-unusual-passphrase-9"


@pytest.fixture
def completed(admin, creator, workflow):
    project = create_project(admin, name="Cardiology", workflow=workflow.public_id)
    case = create_case(creator, title="Chest pain", project=project.public_id)
    walk_to(admin, case, steps(workflow)[-1])
    return case


def assert_completed_cases_error(response):
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "completed_cases"
    assert "completed" in body["message"]


def test_first_sign_up_finds_a_review_workflow_ready(anon):
    response = anon.post(
        f"{API}/auth/signup",
        {"email": "first@example.org", "password": STRONG, "name": "Ada Lovelace"},
    )
    assert response.status_code == 201
    categories = anon.get(f"{API}/tag-categories").json()["results"]
    review = next(c for c in categories if c["name"] == "Review")
    assert review["exclusive"] is True
    assert [t["name"] for t in review["tags"]] == ["Triage", "Clinical review", "Approved"]


def test_adding_a_step_after_the_last_is_refused(as_admin, workflow, completed):
    response = as_admin.post(f"{API}/tags", {"name": "Archived", "category": workflow.public_id})
    assert_completed_cases_error(response)


def test_reordering_the_last_step_is_refused(as_admin, workflow, completed):
    approved = steps(workflow)[-1]
    response = as_admin.patch(f"{API}/tags/{approved.public_id}", {"position": 0})
    assert_completed_cases_error(response)
    case_page = as_admin.get(f"{API}/cases/{completed.public_id}").json()
    assert case_page["review"]["complete"] is True


def test_renaming_the_last_step_still_works(as_admin, workflow, completed):
    approved = steps(workflow)[-1]
    response = as_admin.patch(f"{API}/tags/{approved.public_id}", {"name": "Signed off"})
    assert response.status_code == 200
    assert response.json()["name"] == "Signed off"
