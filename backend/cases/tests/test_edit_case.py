"""edit_case (one atomic save of the edit form) and the deletion log."""

from __future__ import annotations

import pytest

from cases.models import Case
from cases.services import create_case, delete_case, deletion_log, edit_case, update_case
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from tagging.services import create_tag, tags_for

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(creator):
    return create_case(creator, title="Chest pain")


def test_fields_and_tags_together(creator, case):
    tag = create_tag(creator, name="Urgent")
    edited = edit_case(creator, case.public_id, {"title": "New"}, tags=[tag.public_id])
    assert edited.title == "New"
    assert [t.name for t in tags_for("case", edited)] == ["Urgent"]
    assert edited.version == 3


def test_tags_only(creator, case):
    tag = create_tag(creator, name="Urgent")
    edited = edit_case(creator, case.public_id, {}, tags=[tag.public_id], expected_version=1)
    assert edited.version == 2


def test_nothing_to_do(creator, case):
    with pytest.raises(ValidationFailed):
        edit_case(creator, case.public_id, {})
    with pytest.raises(ValidationFailed):
        edit_case(creator, case.public_id, None)


def test_rolls_back_fields_when_tags_fail(creator, case):
    with pytest.raises(NotFound):
        edit_case(creator, case.public_id, {"title": "New"}, tags=["TAAAAAAAAAA"])
    case.refresh_from_db()
    assert (case.title, case.version) == ("Chest pain", 1)


def test_stale_version_checked_once(creator, case):
    tag = create_tag(creator, name="Urgent")
    with pytest.raises(Conflict) as exc:
        edit_case(creator, case.public_id, {"title": "x"}, tags=[], expected_version=4)
    assert exc.value.code == "stale_version"
    edited = edit_case(
        creator, case.public_id, {"title": "x"}, tags=[tag.public_id], expected_version=1
    )
    assert edited.version == 3


def test_update_case_stale_code(creator, case):
    with pytest.raises(Conflict) as exc:
        update_case(creator, case.public_id, {"title": "x"}, expected_version=3)
    assert exc.value.code == "stale_version"


def test_deletion_log_admin_only(admin, creator, case):
    with pytest.raises(PermissionDenied):
        deletion_log(creator)
    delete_case(admin, case.public_id)
    entries = deletion_log(admin)
    assert [e.case_public_id for e in entries] == [case.public_id]
    assert not Case.objects.exists()


def test_deletion_log_limit_is_clamped(admin, creator):
    for i in range(3):
        delete_case(admin, create_case(creator, title=f"c{i}").public_id)
    assert len(deletion_log(admin, limit=0)) == 1
    assert len(deletion_log(admin, limit=10_000)) == 3
