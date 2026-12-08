"""Project board, moving cases between steps, latest cases, removing fields."""

from __future__ import annotations

from urllib.parse import urlencode

import pytest

from attributes.models import AttributeDefinition
from attributes.services import define_attribute, set_attributes
from cases.services import create_case
from projects.services import create_project
from projects.workflows import steps
from tagging.testing import new_workflow

from .conftest import API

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


def board_url(project) -> str:
    return f"{API}/projects/{project.public_id}/board"


def step_url(case) -> str:
    return f"{API}/cases/{case.public_id}/step"


# --- board ------------------------------------------------------------------------------


def test_reader_sees_the_board(as_reader, project, workflow, case):
    response = as_reader.get(board_url(project))
    assert response.status_code == 200
    body = response.json()
    assert body["project"] == {"id": project.public_id, "name": "Cardiology"}
    assert body["workflow"] == {"id": workflow.public_id, "name": "Review"}
    assert [c["step"]["name"] for c in body["columns"]] == ["Triage", "Clinical review", "Approved"]
    triage_column = body["columns"][0]
    assert triage_column["total"] == 1
    card = triage_column["cases"][0]
    assert card["id"] == case.public_id and card["version"] == case.version
    assert [t["name"] for t in card["tags"]] == ["Triage"]


def test_no_step_column_has_a_null_step(as_reader, creator, project):
    create_case(creator, title="Unsorted", project=project.public_id)
    first = as_reader.get(board_url(project)).json()["columns"][0]
    assert first["step"] is None and first["total"] == 1


def test_per_column_query_parameter(as_reader, creator, project, triage):
    for n in range(3):
        create_case(creator, title=f"c{n}", project=project.public_id, tags=[triage.public_id])
    column = as_reader.get(board_url(project), {"per_column": "2"}).json()["columns"][0]
    assert column["total"] == 3 and len(column["cases"]) == 2


@pytest.mark.parametrize("public_id", ["P0000000000", "nope"])
def test_unknown_project_board_is_404(as_reader, public_id):
    response = as_reader.get(f"{API}/projects/{public_id}/board")
    assert response.status_code == 404 and response.json()["code"] == "not_found"


# --- moving a case ------------------------------------------------------------------------


def test_creator_moves_a_case(as_creator, case, review):
    response = as_creator.post(
        step_url(case), {"step": review.public_id, "expected_version": case.version}, format="json"
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["version"] == case.version + 1
    assert [t["name"] for t in body["tags"]] == ["Clinical review"]
    assert body["permissions"]["can_edit"] is True


def test_stale_move_is_409(as_creator, case, review):
    response = as_creator.post(
        step_url(case), {"step": review.public_id, "expected_version": 99}, format="json"
    )
    assert response.status_code == 409 and response.json()["code"] == "stale_version"


def test_reader_cannot_move(as_reader, case, review):
    response = as_reader.post(
        step_url(case), {"step": review.public_id, "expected_version": case.version}, format="json"
    )
    assert response.status_code == 403


def test_step_from_another_workflow_is_400_on_step(as_creator, admin, case):
    other = steps(new_workflow(admin, name="Other", steps=("Elsewhere",)))[0]
    response = as_creator.post(
        step_url(case), {"step": other.public_id, "expected_version": case.version}, format="json"
    )
    assert response.status_code == 400
    assert "step" in response.json()["field_errors"]


@pytest.mark.parametrize(
    "body",
    [{}, {"step": "T0000000000"}, {"expected_version": 1}, {"step": 5, "expected_version": "x"}],
)
def test_move_body_is_validated(as_creator, case, body):
    response = as_creator.post(step_url(case), body, format="json")
    assert response.status_code == 400


def test_move_unknown_case_or_step_is_404(as_creator, case):
    response = as_creator.post(
        f"{API}/cases/C0000000000/step",
        {"step": "T0000000000", "expected_version": 1},
        format="json",
    )
    assert response.status_code == 404


def test_unknown_fields_in_move_are_refused(as_creator, case, review):
    response = as_creator.post(
        step_url(case),
        {"step": review.public_id, "expected_version": case.version, "title": "x"},
        format="json",
    )
    assert response.status_code == 400


# --- projects require a workflow ----------------------------------------------------------


def test_create_project_without_workflow_is_400(as_admin):
    response = as_admin.post(f"{API}/projects", {"name": "Renal"}, format="json")
    assert response.status_code == 400
    assert "workflow" in response.json()["field_errors"]


def test_create_project_with_a_plain_category_is_400(as_admin, admin):
    from tagging.services import create_category, create_tag

    plain = create_category(admin, name="Labels")
    create_tag(admin, name="A", category_public_id=plain.public_id)
    response = as_admin.post(
        f"{API}/projects", {"name": "Renal", "workflow": plain.public_id}, format="json"
    )
    assert response.status_code == 400
    assert "exclusive" in response.json()["field_errors"]["workflow"][0]


def test_admin_switches_workflow(as_admin, admin, project):
    other = new_workflow(admin, name="Second opinion", steps=("Requested", "Given"))
    response = as_admin.patch(
        f"{API}/projects/{project.public_id}",
        {"workflow": other.public_id, "expected_version": project.version},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["workflow"]["name"] == "Second opinion"


def test_project_lists_carry_the_workflow(as_reader, project, workflow):
    found = as_reader.get(f"{API}/projects").json()["results"]
    assert found[0]["workflow"] == {"id": workflow.public_id, "name": "Review"}


def test_category_in_use_cannot_stop_being_exclusive(as_admin, project, workflow):
    response = as_admin.patch(
        f"{API}/tag-categories/{workflow.public_id}", {"exclusive": False}, format="json"
    )
    assert response.status_code == 409 and response.json()["code"] == "workflow_in_use"


# --- latest cases -------------------------------------------------------------------------


def test_latest_cases_for_every_role(as_reader, creator):
    made = [create_case(creator, title=f"c{n}") for n in range(3)]
    body = as_reader.get(f"{API}/cases/latest").json()
    assert [c["id"] for c in body["results"]] == [c.public_id for c in reversed(made)]


def test_latest_cases_limit(as_reader, creator):
    for n in range(3):
        create_case(creator, title=f"c{n}")
    assert len(as_reader.get(f"{API}/cases/latest", {"limit": "2"}).json()["results"]) == 2
    assert len(as_reader.get(f"{API}/cases/latest", {"limit": "zz"}).json()["results"]) == 3


# --- removing custom fields ---------------------------------------------------------------


def test_admin_removes_an_unused_field(as_admin, admin):
    field = define_attribute(admin, entity_type="case", key="k", label="K", data_type="text")
    response = as_admin.delete(f"{API}/attributes/{field.public_id}")
    assert response.status_code == 200 and response.json() == {"values_deleted": 0}
    assert not AttributeDefinition.objects.filter(pk=field.pk).exists()


def test_removing_a_used_field_needs_the_confirmed_count(as_admin, admin, creator):
    field = define_attribute(admin, entity_type="case", key="k", label="Ward", data_type="text")
    case = create_case(creator, title="C")
    set_attributes(creator, "case", case.public_id, {"k": "value"})
    usage = as_admin.get(f"{API}/attributes/{field.public_id}/usage")
    assert usage.status_code == 200 and usage.json() == {"records": 1}
    refused = as_admin.delete(f"{API}/attributes/{field.public_id}")
    assert refused.status_code == 409
    assert refused.json()["code"] == "field_in_use"
    assert refused.json()["message"].startswith('1 case holds a value for "Ward"')
    done = as_admin.delete(f"{API}/attributes/{field.public_id}?confirm_records=1")
    assert done.status_code == 200 and done.json() == {"values_deleted": 1}
    assert as_admin.get(f"{API}/cases/{case.public_id}").json()["attributes"] == {}


@pytest.mark.parametrize("raw", ["x", "-1", "1.5", "١"])
def test_confirmation_must_be_digits(as_admin, admin, raw):
    field = define_attribute(admin, entity_type="case", key="k", label="K", data_type="text")
    query = urlencode({"confirm_records": raw})
    response = as_admin.delete(f"{API}/attributes/{field.public_id}?{query}")
    assert response.status_code == 400
    assert "confirm_records" in response.json()["field_errors"]


def test_creator_cannot_remove_fields_or_see_usage(as_creator, admin):
    field = define_attribute(admin, entity_type="case", key="k", label="K", data_type="text")
    assert as_creator.delete(f"{API}/attributes/{field.public_id}").status_code == 403
    assert as_creator.get(f"{API}/attributes/{field.public_id}/usage").status_code == 403


def test_removing_unknown_field_is_404(as_admin):
    assert as_admin.delete(f"{API}/attributes/A0000000000").status_code == 404
    assert as_admin.get(f"{API}/attributes/A0000000000/usage").status_code == 404


@pytest.mark.parametrize("value", ["", None])
def test_workflow_cannot_be_cleared_on_edit(as_admin, project, value):
    response = as_admin.patch(
        f"{API}/projects/{project.public_id}", {"workflow": value}, format="json"
    )
    assert response.status_code == 400
    project.refresh_from_db()
    assert project.workflow_id is not None
