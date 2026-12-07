import pytest

from accounts.models import Role, User
from accounts.services.profile import update_user
from audit.models import Action, AuditEvent
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed

pytestmark = pytest.mark.django_db


def test_user_edits_own_name_and_bio(reader):
    user = update_user(reader, reader.public_id, {"display_name": "Rex R.", "bio": "Hi\nthere"})
    assert (user.display_name, user.bio) == ("Rex R.", "Hi\nthere")
    event = AuditEvent.objects.get(entity_public_id=reader.public_id, action=Action.UPDATED)
    assert set(event.changes) == {"display_name", "bio"}


@pytest.mark.parametrize(
    "field,value", [("notes", "x"), ("email", "n@example.org"), ("is_active", False)]
)
def test_user_cannot_edit_admin_only_fields_on_self(reader, field, value):
    with pytest.raises(PermissionDenied):
        update_user(reader, reader.public_id, {field: value})


def test_non_admin_cannot_edit_someone_else(creator, reader):
    with pytest.raises(PermissionDenied):
        update_user(creator, reader.public_id, {"bio": "hacked"})


def test_admin_edits_every_editable_field(admin, reader):
    user = update_user(
        admin,
        reader.public_id,
        {"display_name": "Renamed", "email": "renamed@example.org", "bio": "b", "notes": "n"},
    )
    user = User.objects.get(pk=user.pk)
    assert (user.display_name, user.email, user.bio, user.notes) == (
        "Renamed",
        "renamed@example.org",
        "b",
        "n",
    )
    assert User.objects.get_by_natural_key("renamed@example.org") == user


def test_public_id_and_role_are_not_editable_here(admin, reader):
    for field in ("public_id", "role", "password", "email_index"):
        with pytest.raises(PermissionDenied):
            update_user(admin, reader.public_id, {field: "x"})


def test_email_change_to_existing_address_is_a_conflict(admin, make_user):
    a = make_user(email="a@example.org")
    make_user(email="b@example.org")
    with pytest.raises(Conflict):
        update_user(admin, a.public_id, {"email": "B@example.org"})
    a.refresh_from_db()
    assert a.email == "a@example.org"


def test_name_change_updates_search_tokens(admin, reader):
    before = list(reader.name_search_tokens)
    user = update_user(admin, reader.public_id, {"display_name": "Completely Different"})
    assert user.name_search_tokens != before


def test_deactivate_and_reactivate_are_audited(admin, reader):
    update_user(admin, reader.public_id, {"is_active": False})
    update_user(admin, reader.public_id, {"is_active": True})
    actions = list(
        AuditEvent.objects.filter(entity_public_id=reader.public_id)
        .order_by("id")
        .values_list("action", flat=True)
    )
    assert actions[-2:] == [Action.DEACTIVATED, Action.REACTIVATED]


def test_admin_cannot_deactivate_self(admin, make_user):
    make_user(Role.ADMIN)
    with pytest.raises(Conflict) as exc:
        update_user(admin, admin.public_id, {"is_active": False})
    assert exc.value.code == "self_deactivate"


def test_last_admin_cannot_be_deactivated_by_a_former_admin(admin, make_user):
    # Two admins; B deactivates A -> fine. A is now the inactive one.
    b = make_user(Role.ADMIN)
    update_user(b, admin.public_id, {"is_active": False})
    with pytest.raises(PermissionDenied):
        update_user(admin, b.public_id, {"is_active": False})


@pytest.mark.parametrize(
    "changes",
    [{}, None, {"is_active": "no"}, {"display_name": ""}, {"bio": "x" * 2001}, {"email": "bad"}],
)
def test_invalid_updates_are_rejected_without_changes(admin, reader, changes):
    with pytest.raises(ValidationFailed):
        update_user(admin, reader.public_id, changes)
    assert not AuditEvent.objects.filter(entity_public_id=reader.public_id).exists()


def test_unchanged_values_produce_no_audit_event(admin, reader):
    update_user(admin, reader.public_id, {"display_name": reader.display_name})
    assert not AuditEvent.objects.filter(entity_public_id=reader.public_id).exists()


def test_unknown_user(admin):
    with pytest.raises(NotFound):
        update_user(admin, "U0000000000", {"bio": "x"})
