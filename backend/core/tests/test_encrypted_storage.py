"""PII really is ciphertext in PostgreSQL, and the fields behave safely."""

import pytest
from django.core.exceptions import FieldError
from django.db import connection

from accounts.models import User, UserAvatar
from accounts.services.avatars import set_avatar
from attributes.services import define_attribute, set_attributes
from audit.models import AuditEvent
from core import crypto

pytestmark = pytest.mark.django_db


def raw_row(table, pk_col, pk, *cols):
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT {", ".join(cols)} FROM "{table}" WHERE "{pk_col}" = %s',  # noqa: S608
            [pk],
        )
        return cursor.fetchone()


def test_user_pii_columns_are_ciphertext(make_user):
    user = make_user(email="grace@example.org", name="Grace Hopper", bio="Rear admiral")
    email, name, bio = raw_row("athena_user", "id", user.pk, "email", "display_name", "bio")
    for stored, plain in [
        (email, "grace@example.org"),
        (name, "Grace Hopper"),
        (bio, "Rear admiral"),
    ]:
        assert plain not in stored
        assert crypto.decrypt_str(stored) == plain
    reloaded = User.objects.get(pk=user.pk)
    assert (reloaded.email, reloaded.display_name, reloaded.bio) == (
        "grace@example.org",
        "Grace Hopper",
        "Rear admiral",
    )


def test_avatar_is_ciphertext(admin, png_bytes):
    set_avatar(admin, admin.public_id, png_bytes)
    (stored,) = raw_row("athena_user_avatar", "user_id", admin.pk, "image")
    assert not stored.startswith("\x89PNG")
    assert crypto.decrypt_bytes(stored).startswith(b"\x89PNG")
    assert UserAvatar.objects.get(user=admin).image.startswith(b"\x89PNG")


def test_user_custom_fields_and_audit_payloads_are_ciphertext(admin, make_user):
    target = make_user()
    define_attribute(admin, entity_type="user", key="phone", label="Phone", data_type="text")
    set_attributes(admin, "user", target.public_id, {"phone": "+1 555 0100"})
    (value,) = raw_row("athena_user_attribute_value", "entity_id", target.pk, "value")
    assert "555" not in value
    event = AuditEvent.objects.filter(entity_public_id=target.public_id).latest("id")
    (changes,) = raw_row("athena_audit_event", "id", event.pk, "changes")
    assert "555" not in changes
    assert event.changes["attributes"]["phone"]["to"] == "+1 555 0100"


@pytest.mark.parametrize("lookup", ["email", "email__icontains", "display_name__startswith"])
def test_sql_filters_on_encrypted_columns_are_refused(lookup):
    with pytest.raises(FieldError):
        list(User.objects.filter(**{lookup: "x"}))


def test_isnull_is_still_allowed():
    assert list(User.objects.filter(email__isnull=True)) == []


def test_wrong_key_fails_closed_instead_of_returning_garbage(make_user, settings):
    from cryptography.fernet import Fernet

    user = make_user()
    settings.ATHENA_FIELD_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    crypto.reset_key_cache()
    try:
        with pytest.raises(crypto.DecryptionError):
            User.objects.get(pk=user.pk)
    finally:
        crypto.reset_key_cache()
