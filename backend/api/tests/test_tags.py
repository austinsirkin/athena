"""Tags, categories and Admin-named review workflows over HTTP."""

from __future__ import annotations

import pytest

from cases.services import create_case
from tagging.services import create_category, create_tag

from .conftest import API

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(creator):
    return create_case(creator, title="Chest pain")


def make_workflow(client, name="Review", steps=("Triage", "Clinical review", "Approved")):
    created = client.post(f"{API}/tag-categories", {"name": name, "exclusive": True})
    assert created.status_code == 201, created.content
    category = created.json()
    ids = []
    for position, step in enumerate(steps):
        tag = client.post(
            f"{API}/tags", {"name": step, "category": category["id"], "position": position}
        )
        assert tag.status_code == 201, tag.content
        ids.append(tag.json()["id"])
    return category["id"], ids


def test_admin_builds_named_review_workflow(as_admin, as_reader):
    category_id, _ = make_workflow(as_admin)
    categories = as_reader.get(f"{API}/tag-categories").json()["results"]
    review = next(c for c in categories if c["id"] == category_id)
    assert review["exclusive"] is True
    assert [t["name"] for t in review["tags"]] == ["Triage", "Clinical review", "Approved"]


def test_admin_renames_a_step(as_admin):
    _, steps = make_workflow(as_admin)
    response = as_admin.patch(f"{API}/tags/{steps[1]}", {"name": "Doctor review"})
    assert response.status_code == 200
    assert response.json()["name"] == "Doctor review"


def test_moving_a_case_through_steps_replaces_the_step(as_admin, as_creator, case):
    _, steps = make_workflow(as_admin)
    for step in steps[:-1]:
        response = as_creator.post(f"{API}/cases/{case.public_id}/tags", {"tag": step})
        assert response.json() == {"changed": True}
    # the last step is the approval, an Admin's
    response = as_admin.post(f"{API}/cases/{case.public_id}/tags", {"tag": steps[-1]})
    assert response.json() == {"changed": True}
    tags = as_creator.get(f"{API}/cases/{case.public_id}").json()["tags"]
    assert [t["name"] for t in tags] == ["Approved"]
    history = as_creator.get(f"{API}/cases/{case.public_id}/history").json()["results"]
    assert {"tagged", "untagged"} <= {e["action"] for e in history}


def test_restricted_workflow_steps_are_admin_only(as_admin, as_creator, admin, case):
    category = create_category(admin, name="Sign-off", is_exclusive=True, is_restricted=True)
    tag = create_tag(admin, name="Approved", category_public_id=category.public_id)
    refused = as_creator.post(f"{API}/cases/{case.public_id}/tags", {"tag": tag.public_id})
    assert refused.status_code == 403
    allowed = as_admin.post(f"{API}/cases/{case.public_id}/tags", {"tag": tag.public_id})
    assert allowed.status_code == 200


def test_remove_tag_from_case(as_creator, creator, case):
    tag = create_tag(creator, name="Urgent")
    as_creator.post(f"{API}/cases/{case.public_id}/tags", {"tag": tag.public_id})
    response = as_creator.delete(f"{API}/cases/{case.public_id}/tags/{tag.public_id}")
    assert response.json() == {"changed": True}
    response = as_creator.delete(f"{API}/cases/{case.public_id}/tags/{tag.public_id}")
    assert response.json() == {"changed": False}


def test_reader_cannot_tag(as_reader, creator, case):
    tag = create_tag(creator, name="Urgent")
    response = as_reader.post(f"{API}/cases/{case.public_id}/tags", {"tag": tag.public_id})
    assert response.status_code == 403


def test_users_and_projects_are_tagged_by_admins(as_admin, as_creator, admin, reader):
    tag = create_tag(admin, name="Mentor")
    assert (
        as_creator.post(f"{API}/users/{reader.public_id}/tags", {"tag": tag.public_id}).status_code
        == 403
    )
    response = as_admin.post(f"{API}/users/{reader.public_id}/tags", {"tag": tag.public_id})
    assert response.json() == {"changed": True}


def test_apply_unknown_tag_is_404(as_creator, case):
    response = as_creator.post(f"{API}/cases/{case.public_id}/tags", {"tag": "TAAAAAAAAAA"})
    assert response.status_code == 404


def test_apply_tag_needs_tag_field(as_creator, case):
    response = as_creator.post(f"{API}/cases/{case.public_id}/tags", {})
    assert response.status_code == 400
    assert "tag" in response.json()["field_errors"]


def test_creator_creates_plain_label(as_creator):
    response = as_creator.post(f"{API}/tags", {"name": "Follow-up", "color": "#aa00cc"})
    assert response.status_code == 201
    assert response.json()["color"] == "#AA00CC"
    assert response.json()["category"] is None


def test_reader_cannot_create_tags(as_reader):
    assert as_reader.post(f"{API}/tags", {"name": "x"}).status_code == 403


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "x", "color": "red"}, "color"),
        ({"name": "x" * 61}, "name"),
    ],
)
def test_tag_validation(as_admin, payload, field):
    response = as_admin.post(f"{API}/tags", payload)
    assert response.status_code == 400
    assert field in response.json()["field_errors"]


def test_duplicate_tag_conflicts(as_admin):
    as_admin.post(f"{API}/tags", {"name": "Urgent"})
    assert as_admin.post(f"{API}/tags", {"name": "urgent"}).status_code == 409


def test_only_admins_edit_or_retire_tags(as_admin, as_creator, creator):
    tag = create_tag(creator, name="Old")
    assert as_creator.patch(f"{API}/tags/{tag.public_id}", {"is_active": False}).status_code == 403
    response = as_admin.patch(f"{API}/tags/{tag.public_id}", {"is_active": False})
    assert response.json()["is_active"] is False


def test_tag_search_and_applies_to(as_reader, admin):
    users_only = create_category(
        admin, name="Teams", applies_to_cases=False, applies_to_projects=False
    )
    create_tag(admin, name="Urgent")
    create_tag(admin, name="Urology team", category_public_id=users_only.public_id)
    names = [t["name"] for t in as_reader.get(f"{API}/tags", {"q": "ur"}).json()["results"]]
    assert names == ["Urgent", "Urology team"]
    for_cases = as_reader.get(f"{API}/tags", {"q": "ur", "applies_to": "case"}).json()["results"]
    assert [t["name"] for t in for_cases] == ["Urgent"]


def test_tag_search_rejects_unknown_record_type(as_reader):
    response = as_reader.get(f"{API}/tags", {"applies_to": "planet"})
    assert response.status_code == 400


def test_categories_admin_only_writes(as_creator):
    response = as_creator.post(f"{API}/tag-categories", {"name": "Review"})
    assert response.status_code == 403


def test_category_needs_name(as_admin):
    response = as_admin.post(f"{API}/tag-categories", {"exclusive": True})
    assert response.status_code == 400
    assert "name" in response.json()["field_errors"]


def test_making_category_exclusive_with_crowded_records_conflicts(as_admin, admin, creator, case):
    category = create_category(admin, name="Labels")
    for name in ("A", "B"):
        tag = create_tag(admin, name=name, category_public_id=category.public_id)
        as_admin.post(f"{API}/cases/{case.public_id}/tags", {"tag": tag.public_id})
    response = as_admin.patch(f"{API}/tag-categories/{category.public_id}", {"exclusive": True})
    assert response.status_code == 409
    assert response.json()["code"] == "exclusive_violation"


def test_category_detail_and_unknown(as_reader, admin):
    category = create_category(admin, name="Review")
    assert as_reader.get(f"{API}/tag-categories/{category.public_id}").json()["name"] == "Review"
    assert as_reader.get(f"{API}/tag-categories/GAAAAAAAAAA").status_code == 404


def test_tag_detail(as_reader, creator):
    tag = create_tag(creator, name="Urgent")
    assert as_reader.get(f"{API}/tags/{tag.public_id}").json()["name"] == "Urgent"
    assert as_reader.get(f"{API}/tags/TAAAAAAAAAA").status_code == 404


def test_admin_renames_workflow_category(as_admin, admin):
    category = create_category(admin, name="Review", is_exclusive=True)
    response = as_admin.patch(
        f"{API}/tag-categories/{category.public_id}", {"name": "Clinical sign-off"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Clinical sign-off"
    assert response.json()["exclusive"] is True
