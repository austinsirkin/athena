"""edit_user: profile fields, custom fields and tags in one atomic save."""

from __future__ import annotations

import pytest

from accounts.services.profile import edit_user
from attributes.services import define_attribute, read_values
from core.exceptions import NotFound, PermissionDenied, ValidationFailed
from tagging.services import create_tag, tags_for

pytestmark = pytest.mark.django_db


def test_admin_edits_everything(admin, reader):
    define_attribute(admin, entity_type="user", key="badge", label="B", data_type="text")
    tag = create_tag(admin, name="Mentor")
    user = edit_user(
        admin,
        reader.public_id,
        {"display_name": "Renamed"},
        attributes={"badge": "7"},
        tags=[tag.public_id],
    )
    assert user.display_name == "Renamed"
    assert read_values("user", user) == {"badge": "7"}
    assert [t.name for t in tags_for("user", user)] == ["Mentor"]


def test_self_edit_of_name(reader):
    assert edit_user(reader, reader.public_id, {"bio": "Hi"}).bio == "Hi"


def test_self_cannot_set_custom_fields_or_tags(reader):
    with pytest.raises(PermissionDenied):
        edit_user(reader, reader.public_id, {}, attributes={})
    with pytest.raises(PermissionDenied):
        edit_user(reader, reader.public_id, {}, tags=[])


def test_nothing_to_do(admin, reader):
    with pytest.raises(ValidationFailed):
        edit_user(admin, reader.public_id, {})
    with pytest.raises(ValidationFailed):
        edit_user(admin, reader.public_id, "not a mapping")


def test_rolls_back_profile_when_tags_fail(admin, reader):
    original = reader.display_name
    with pytest.raises(NotFound):
        edit_user(admin, reader.public_id, {"display_name": "New"}, tags=["TAAAAAAAAAA"])
    reader.refresh_from_db()
    assert reader.display_name == original
