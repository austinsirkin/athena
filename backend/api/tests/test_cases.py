"""Case endpoints: create, read, update, delete, search, dashboard, history."""

from __future__ import annotations

import pytest

from attributes.services import define_attribute
from cases.models import Case, CaseDeletionLog
from cases.services import create_case
from projects.services import create_project, update_project
from tagging.services import create_category, create_tag
from tagging.testing import review_workflow_id

from .conftest import API

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin):
    return create_project(admin, workflow=review_workflow_id(admin), name="Cardiology")


@pytest.fixture
def case(creator):
    return create_case(creator, title="Chest pain triage", description="Intermittent pain")


@pytest.fixture
def review(admin):
    category = create_category(admin, name="Review", is_exclusive=True)
    steps = [
        create_tag(admin, name=name, category_public_id=category.public_id, position=i)
        for i, name in enumerate(["Triage", "Clinical review", "Approved"])
    ]
    return category, steps


def url(case_or_id, suffix: str = "") -> str:
    public_id = getattr(case_or_id, "public_id", case_or_id)
    return f"{API}/cases/{public_id}{suffix}"


# --- create ---------------------------------------------------------------------------


def test_creator_creates_case_with_everything(as_creator, admin, creator, reader, project):
    define_attribute(admin, entity_type="case", key="severity", label="S", data_type="number")
    tag = create_tag(creator, name="Urgent")
    response = as_creator.post(
        f"{API}/cases",
        {
            "title": "  Chest   pain ",
            "description": "Line one\nLine two",
            "project": project.public_id,
            "assignee": reader.public_id,
            "tags": [tag.public_id],
            "attributes": {"severity": "4.50"},
        },
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["title"] == "Chest pain"
    assert body["description"] == "Line one\nLine two"
    assert body["project"] == {"id": project.public_id, "name": "Cardiology"}
    assert body["assignee"] == {"id": reader.public_id, "name": reader.display_name}
    assert body["created_by"]["id"] == creator.public_id
    assert body["updated_by"]["id"] == creator.public_id
    assert body["version"] == 1
    assert [t["name"] for t in body["tags"]] == ["Urgent"]
    assert body["attributes"] == {"severity": "4.5"}
    assert body["permissions"] == {"can_edit": True, "can_delete": False}
    assert body["created_at"] and body["updated_at"]


def test_reader_cannot_create(as_reader):
    response = as_reader.post(f"{API}/cases", {"title": "x"})
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert not Case.objects.exists()


def test_anonymous_cannot_create(anon):
    assert anon.post(f"{API}/cases", {"title": "x"}).status_code == 401


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({}, "title"),
        ({"title": "   "}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"title": "ok", "nonsense": 1}, "nonsense"),
        ({"title": "ok", "tags": "T123"}, "tags"),
        ({"title": "ok", "attributes": ["x"]}, "attributes"),
        ({"title": "ok", "attributes": {"nope": 1}}, "nope"),
    ],
)
def test_create_validation(as_creator, payload, field):
    response = as_creator.post(f"{API}/cases", payload)
    assert response.status_code == 400
    assert field in response.json()["field_errors"]
    assert not Case.objects.exists()


def test_create_with_unknown_project_is_404(as_creator):
    response = as_creator.post(f"{API}/cases", {"title": "x", "project": "PAAAAAAAAAA"})
    assert response.status_code == 404
    assert not Case.objects.exists()


def test_create_in_archived_project_is_refused(as_creator, admin, project):
    update_project(admin, project.public_id, {"is_archived": True})
    response = as_creator.post(f"{API}/cases", {"title": "x", "project": project.public_id})
    assert response.status_code == 400
    assert "project" in response.json()["field_errors"]


def test_create_with_required_custom_field_missing(as_creator, admin):
    define_attribute(
        admin, entity_type="case", key="mrn", label="M", data_type="text", is_required=True
    )
    response = as_creator.post(f"{API}/cases", {"title": "x"})
    assert response.status_code == 400
    assert "mrn" in response.json()["field_errors"]


# --- read -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("client_fixture", "can_edit", "can_delete"),
    [("as_reader", False, False), ("as_creator", True, False), ("as_admin", True, True)],
)
def test_detail_reports_permissions_by_role(request, case, client_fixture, can_edit, can_delete):
    client = request.getfixturevalue(client_fixture)
    body = client.get(url(case)).json()
    assert body["id"] == case.public_id
    assert body["permissions"] == {"can_edit": can_edit, "can_delete": can_delete}


@pytest.mark.parametrize("bad_id", ["CAAAAAAAAAA", "nope", "1", "C123", "UAAAAAAAAAA"])
def test_unknown_or_malformed_case_is_404(as_reader, bad_id):
    response = as_reader.get(url(bad_id))
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_detail_needs_sign_in(anon, case):
    assert anon.get(url(case)).status_code == 401


def test_no_integer_ids_leak(as_reader, case):
    body = as_reader.get(url(case)).json()
    assert str(case.pk) not in {str(v) for v in body.values() if not isinstance(v, dict | list)}
    assert "pk" not in body


# --- update ---------------------------------------------------------------------------


def test_creator_updates_case_and_version_bumps(as_creator, case, reader):
    response = as_creator.patch(
        url(case), {"title": "New title", "assignee": reader.public_id, "expected_version": 1}
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["title"] == "New title"
    assert body["assignee"]["id"] == reader.public_id
    assert body["version"] == 2


def test_stale_version_is_a_conflict(as_creator, case):
    as_creator.patch(url(case), {"title": "First", "expected_version": 1})
    response = as_creator.patch(url(case), {"title": "Second", "expected_version": 1})
    assert response.status_code == 409
    assert response.json()["code"] == "stale_version"
    case.refresh_from_db()
    assert case.title == "First"


def test_reader_cannot_update(as_reader, case):
    response = as_reader.patch(url(case), {"title": "x"})
    assert response.status_code == 403


def test_empty_patch_is_invalid(as_creator, case):
    response = as_creator.patch(url(case), {})
    assert response.status_code == 400


def test_patch_cannot_touch_system_fields(as_admin, case):
    response = as_admin.patch(url(case), {"id": "CAAAAAAAAAA", "created_by": "UAAAAAAAAAA"})
    assert response.status_code == 400
    assert set(response.json()["field_errors"]) == {"id", "created_by"}


def test_patch_sets_complete_tag_set(as_creator, case, creator):
    a = create_tag(creator, name="Alpha")
    b = create_tag(creator, name="Beta")
    first = as_creator.patch(
        url(case), {"tags": [a.public_id, b.public_id], "expected_version": 1}
    ).json()
    assert {t["name"] for t in first["tags"]} == {"Alpha", "Beta"}
    second = as_creator.patch(url(case), {"tags": [b.public_id], "expected_version": 2}).json()
    assert [t["name"] for t in second["tags"]] == ["Beta"]
    assert second["version"] == 3


def test_patch_tags_with_stale_version_conflicts(as_creator, case, creator):
    tag = create_tag(creator, name="Alpha")
    response = as_creator.patch(url(case), {"tags": [tag.public_id], "expected_version": 9})
    assert response.status_code == 409


def test_patch_is_all_or_nothing(as_creator, case):
    response = as_creator.patch(
        url(case), {"title": "Changed", "tags": ["TAAAAAAAAAA"], "expected_version": 1}
    )
    assert response.status_code == 404
    case.refresh_from_db()
    assert case.title == "Chest pain triage" and case.version == 1


def test_two_review_steps_at_once_are_refused(as_creator, case, review):
    _, steps = review
    response = as_creator.patch(
        url(case), {"tags": [steps[0].public_id, steps[1].public_id], "expected_version": 1}
    )
    assert response.status_code == 400
    assert "tags" in response.json()["field_errors"]


def test_custom_fields_update_and_clear(as_creator, admin, case):
    define_attribute(admin, entity_type="case", key="ward", label="W", data_type="text")
    set_body = as_creator.patch(
        url(case), {"attributes": {"ward": "4B"}, "expected_version": 1}
    ).json()
    assert set_body["attributes"] == {"ward": "4B"}
    cleared = as_creator.patch(
        url(case), {"attributes": {"ward": None}, "expected_version": 2}
    ).json()
    assert cleared["attributes"] == {}


def test_custom_field_type_errors_name_the_field(as_creator, admin, case):
    define_attribute(admin, entity_type="case", key="severity", label="S", data_type="number")
    response = as_creator.patch(
        url(case), {"attributes": {"severity": "high"}, "expected_version": 1}
    )
    assert response.status_code == 400
    assert "severity" in response.json()["field_errors"]


# --- delete ---------------------------------------------------------------------------


def test_admin_deletes_case_and_it_is_logged(as_admin, admin, case):
    response = as_admin.delete(url(case))
    assert response.status_code == 204
    assert not Case.objects.filter(pk=case.pk).exists()
    log = CaseDeletionLog.objects.get()
    assert (log.case_public_id, log.deleted_by) == (case.public_id, admin)
    assert as_admin.get(url(case)).status_code == 404
    deleted = as_admin.get(f"{API}/cases/deleted").json()["results"]
    assert deleted[0]["case_id"] == case.public_id
    assert deleted[0]["deleted_by"]["id"] == admin.public_id


@pytest.mark.parametrize("client_fixture", ["as_reader", "as_creator"])
def test_only_admins_delete(request, case, client_fixture):
    response = request.getfixturevalue(client_fixture).delete(url(case))
    assert response.status_code == 403
    assert Case.objects.filter(pk=case.pk).exists()


def test_delete_with_stale_version_conflicts(as_admin, case):
    response = as_admin.delete(url(case) + "?expected_version=7")
    assert response.status_code == 409
    assert Case.objects.filter(pk=case.pk).exists()


def test_delete_unknown_case_is_404(as_admin):
    assert as_admin.delete(url("CAAAAAAAAAA")).status_code == 404


@pytest.mark.parametrize("client_fixture", ["as_reader", "as_creator"])
def test_deletion_log_is_admin_only(request, client_fixture):
    response = request.getfixturevalue(client_fixture).get(f"{API}/cases/deleted")
    assert response.status_code == 403


# --- history --------------------------------------------------------------------------


def test_history_lists_changes_newest_first(as_reader, as_creator, case):
    as_creator.patch(url(case), {"title": "Renamed", "expected_version": 1})
    events = as_reader.get(url(case, "/history")).json()["results"]
    assert [e["action"] for e in events] == ["updated", "created"]
    assert events[0]["changes"]["title"] == {"from": "Chest pain triage", "to": "Renamed"}
    assert events[0]["version"] == 2
    assert events[0]["actor"]["name"]


def test_history_survives_deletion(as_admin, case):
    as_admin.delete(url(case))
    events = as_admin.get(url(case, "/history")).json()["results"]
    assert events[0]["action"] == "deleted"


@pytest.mark.parametrize("bad_id", ["CAAAAAAAAAA", "garbage"])
def test_history_of_unknown_case_is_404(as_reader, bad_id):
    assert as_reader.get(url(bad_id, "/history")).status_code == 404


# --- search ---------------------------------------------------------------------------


@pytest.fixture
def corpus(creator, reader, project):
    return {
        "chest": create_case(creator, title="Chest pain triage", project=project.public_id),
        "fall": create_case(creator, title="Fall in ward 4", assignee=reader.public_id),
        "rash": create_case(creator, title="Rash", description="Itchy rash after chest x-ray"),
    }


def search(client, **params):
    response = client.get(f"{API}/cases", params)
    assert response.status_code == 200, response.content
    return [c["id"] for c in response.json()["results"]]


def test_search_by_exact_id(as_reader, corpus):
    target = corpus["fall"].public_id
    assert search(as_reader, q=target.lower()) == [target]


def test_search_by_id_prefix(as_reader, corpus):
    target = corpus["fall"].public_id
    assert target in search(as_reader, q=target[:6])


def test_search_by_text_fragment_ranks_title_prefix_first(as_reader, corpus):
    found = search(as_reader, q="chest")
    assert found[0] == corpus["chest"].public_id
    assert corpus["rash"].public_id in found


def test_search_as_you_type_every_prefix_answers(as_reader, corpus):
    for end in range(1, len("Chest pain") + 1):
        found = search(as_reader, q="Chest pain"[:end])
        assert corpus["chest"].public_id in found


def test_search_filters_combine(as_reader, corpus, project, reader):
    assert search(as_reader, project=project.public_id) == [corpus["chest"].public_id]
    assert search(as_reader, assignee=reader.public_id) == [corpus["fall"].public_id]
    assert search(as_reader, q="chest", project=project.public_id) == [corpus["chest"].public_id]


def test_search_by_tags_requires_all(as_reader, corpus, creator):
    from tagging.services import apply_tag

    a, b = create_tag(creator, name="A1"), create_tag(creator, name="B1")
    for tag in (a, b):
        apply_tag(creator, "case", corpus["rash"].public_id, tag.public_id)
    apply_tag(creator, "case", corpus["fall"].public_id, a.public_id)
    both = search(as_reader, tag=[a.public_id, b.public_id])
    assert both == [corpus["rash"].public_id]


def test_empty_search_returns_nothing(as_reader, corpus):
    assert search(as_reader) == []
    assert search(as_reader, q="   ") == []


@pytest.mark.parametrize("q", ["%", "_", "' OR 1=1 --", "\x00", "a" * 5000, "<script>"])
def test_hostile_search_input_is_harmless(as_reader, corpus, q):
    assert search(as_reader, q=q) == []


def test_search_with_unknown_filter_id_is_404(as_reader):
    assert as_reader.get(f"{API}/cases", {"project": "PAAAAAAAAAA"}).status_code == 404


@pytest.mark.parametrize(("limit", "expected"), [("1", 1), ("abc", 3), ("-5", 1), ("9999", 3)])
def test_search_limit_is_clamped(as_reader, creator, limit, expected):
    for i in range(3):
        create_case(creator, title=f"Alpha {i}")
    assert len(search(as_reader, q="Alpha", limit=limit)) == expected


# --- dashboard ------------------------------------------------------------------------


def test_dashboard_shows_my_ten_most_recent(as_creator, creator, make_user):
    cases = [create_case(creator, title=f"Case {i}") for i in range(12)]
    other = create_case(make_user("creator"), title="Not mine")
    found = [c["id"] for c in as_creator.get(f"{API}/cases/recent").json()["results"]]
    assert found == [c.public_id for c in reversed(cases)][:10]
    assert other.public_id not in found


def test_dashboard_for_reader_includes_assigned(as_reader, creator, reader):
    assigned = create_case(creator, title="For you", assignee=reader.public_id)
    found = [c["id"] for c in as_reader.get(f"{API}/cases/recent").json()["results"]]
    assert found == [assigned.public_id]


@pytest.mark.parametrize("body", [[], ["title"], "title", 5])
def test_non_object_body_is_400(as_creator, body):
    response = as_creator.post(f"{API}/cases", body)
    assert response.status_code == 400
    assert not Case.objects.exists()


def test_update_without_expected_version_is_refused(as_creator, case):
    response = as_creator.patch(url(case), {"title": "Blind write"})
    assert response.status_code == 400
    assert "expected_version" in response.json()["field_errors"]
    case.refresh_from_db()
    assert case.title != "Blind write"
