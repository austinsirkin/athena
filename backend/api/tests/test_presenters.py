"""Pure rendering helpers."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from accounts.models import Role
from api import presenters
from cases.models import Case
from cases.services import create_case
from core.entities import EntityType
from tagging.services import apply_tag, create_tag


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("4.5000000000"), "4.5"),
        (Decimal("100"), "100"),
        (Decimal("1E+2"), "100"),
        (Decimal("-0.0"), "0"),
        (Decimal("0.0000000001"), "0.0000000001"),
        (dt.date(2026, 1, 2), "2026-01-02"),
        (dt.datetime(2026, 1, 2, 3, 4, tzinfo=dt.UTC), "2026-01-02T03:04:00+00:00"),
        (True, True),
        ("text", "text"),
        (None, None),
    ],
)
def test_json_value(value, expected):
    assert presenters.json_value(value) == expected


def test_refs_handle_none():
    assert presenters.user_ref(None) is None
    assert presenters.project_ref(None) is None
    assert presenters.category_ref(None) is None
    assert presenters.iso(None) is None


@pytest.mark.django_db
def test_can_see_private(admin, creator, reader):
    assert presenters.can_see_private(reader, reader)
    assert presenters.can_see_private(admin, reader)
    assert not presenters.can_see_private(creator, reader)


@pytest.mark.django_db
def test_bulk_loaders_handle_empty_lists():
    assert presenters.bulk_tags(EntityType.CASE, []) == {}
    assert presenters.bulk_attributes(EntityType.CASE, []) == {}


@pytest.mark.django_db
def test_case_list_uses_constant_queries(creator, django_assert_max_num_queries):
    tag = create_tag(creator, name="Urgent")
    cases = []
    for i in range(15):
        case = create_case(creator, title=f"Case {i}")
        apply_tag(creator, "case", case.public_id, tag.public_id)
        cases.append(case.pk)
    cases = list(Case.objects.filter(pk__in=cases))  # as the API loads them
    with django_assert_max_num_queries(8):
        rendered = presenters.case_list(cases)
    assert all(row["tags"][0]["name"] == "Urgent" for row in rendered)


@pytest.mark.django_db
def test_me_dict_permissions_follow_role(make_user):
    for role, can_create, is_admin in [
        (Role.READER, False, False),
        (Role.CREATOR, True, False),
        (Role.ADMIN, True, True),
    ]:
        body = presenters.me_dict(make_user(role), None)
        assert body["permissions"]["can_create_cases"] is can_create
        assert body["permissions"]["is_admin"] is is_admin
