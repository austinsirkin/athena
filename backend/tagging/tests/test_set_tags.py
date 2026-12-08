"""set_tags: make a record's tags exactly a given set."""

from __future__ import annotations

import pytest

from audit.models import Action, AuditEvent
from cases.services import create_case
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from tagging import services
from tagging.services import create_category, create_tag, set_tags, tags_for

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(creator):
    return create_case(creator, title="Chest pain")


def names(case):
    return sorted(t.name for t in tags_for("case", case))


def test_adds_and_removes_with_one_version_bump(creator, case):
    a, b, c = (create_tag(creator, name=n) for n in "ABC")
    assert set_tags(creator, "case", case.public_id, [a.public_id, b.public_id]) is True
    case.refresh_from_db()
    assert names(case) == ["A", "B"] and case.version == 2
    assert set_tags(creator, "case", case.public_id, [b.public_id, c.public_id]) is True
    case.refresh_from_db()
    assert names(case) == ["B", "C"] and case.version == 3
    actions = AuditEvent.objects.filter(entity_public_id=case.public_id).values_list(
        "action", flat=True
    )
    assert list(actions).count(Action.UNTAGGED) == 1


def test_same_set_is_a_no_op(creator, case):
    tag = create_tag(creator, name="A")
    set_tags(creator, "case", case.public_id, [tag.public_id])
    assert set_tags(creator, "case", case.public_id, [tag.public_id, tag.public_id]) is False
    case.refresh_from_db()
    assert case.version == 2


def test_empty_list_clears(creator, case):
    tag = create_tag(creator, name="A")
    set_tags(creator, "case", case.public_id, [tag.public_id])
    set_tags(creator, "case", case.public_id, [])
    assert names(case) == []


@pytest.mark.parametrize("bad", ["TAAAAAAAAAA", None, [1], {"a": 1}])
def test_rejects_non_list(creator, case, bad):
    with pytest.raises(ValidationFailed):
        set_tags(creator, "case", case.public_id, bad)


def test_too_many_tags(creator, case, monkeypatch):
    monkeypatch.setattr(services, "MAX_TAGS_PER_RECORD", 1)
    with pytest.raises(ValidationFailed):
        set_tags(creator, "case", case.public_id, ["TAAAAAAAAAA", "TBBBBBBBBBB"])


def test_unknown_tag_changes_nothing(creator, case):
    tag = create_tag(creator, name="A")
    with pytest.raises(NotFound):
        set_tags(creator, "case", case.public_id, [tag.public_id, "TAAAAAAAAAA"])
    assert names(case) == []


def test_two_steps_of_one_workflow_refused(admin, creator, case):
    review = create_category(admin, name="Review", is_exclusive=True)
    one, two = (
        create_tag(admin, name=n, category_public_id=review.public_id) for n in ("One", "Two")
    )
    with pytest.raises(ValidationFailed):
        set_tags(creator, "case", case.public_id, [one.public_id, two.public_id])


def test_replacing_workflow_step(admin, creator, case):
    review = create_category(admin, name="Review", is_exclusive=True)
    one, two = (
        create_tag(admin, name=n, category_public_id=review.public_id) for n in ("One", "Two")
    )
    set_tags(creator, "case", case.public_id, [one.public_id])
    set_tags(admin, "case", case.public_id, [two.public_id])  # the last step: an approval
    assert names(case) == ["Two"]


def test_restricted_tags_need_admin_to_add_or_remove(admin, creator, case):
    locked = create_category(admin, name="Sign-off", is_restricted=True)
    tag = create_tag(admin, name="Signed", category_public_id=locked.public_id)
    with pytest.raises(PermissionDenied):
        set_tags(creator, "case", case.public_id, [tag.public_id])
    set_tags(admin, "case", case.public_id, [tag.public_id])
    with pytest.raises(PermissionDenied):
        set_tags(creator, "case", case.public_id, [])
    assert names(case) == ["Signed"]


def test_reader_cannot_set_tags(reader, case):
    with pytest.raises(PermissionDenied):
        set_tags(reader, "case", case.public_id, [])


def test_stale_version(creator, case):
    with pytest.raises(Conflict) as exc:
        set_tags(creator, "case", case.public_id, [], expected_version=5)
    assert exc.value.code == "stale_version"


def test_user_tags_need_admin(admin, creator, reader):
    tag = create_tag(admin, name="Mentor")
    with pytest.raises(PermissionDenied):
        set_tags(creator, "user", reader.public_id, [tag.public_id])
    assert set_tags(admin, "user", reader.public_id, [tag.public_id]) is True


def test_retired_tag_cannot_be_added(admin, creator, case):
    tag = create_tag(admin, name="Old")
    services.update_tag(admin, tag.public_id, {"is_active": False})
    with pytest.raises(ValidationFailed):
        set_tags(creator, "case", case.public_id, [tag.public_id])
