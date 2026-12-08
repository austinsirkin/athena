import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command

from accounts.models import User
from accounts.services.avatars import set_avatar
from accounts.services.queries import find_user_by_email, search_users
from audit.models import AuditEvent
from cases.services import create_case
from core import crypto
from core.management.commands.reencrypt_pii import encrypted_columns

pytestmark = pytest.mark.django_db


@pytest.fixture
def restore_keys():
    yield
    crypto.reset_key_cache()


def test_encrypted_columns_are_discovered():
    tables = {table: cols for table, _, cols in encrypted_columns()}
    assert set(tables["athena_user"]) == {"email", "display_name", "bio", "notes"}
    assert tables["athena_user_avatar"] == ["image"]
    assert tables["athena_audit_event"] == ["changes"]
    assert tables["athena_user_attribute_value"] == ["value"]
    assert "athena_case" not in tables  # case content is not PII


def test_key_rotation_end_to_end(settings, make_user, png_bytes, restore_keys):
    old_keys = crypto.parse_encryption_keys(crypto._setting(crypto.ENCRYPTION_KEYS_SETTING))
    user = make_user(email="rotate@example.org", name="Rota Tion")
    set_avatar(user, user.public_id, png_bytes)
    User.objects.create_user("second@example.org", None)
    create_case(make_user("admin"), title="x")
    new_key = Fernet.generate_key().decode()
    settings.ATHENA_FIELD_ENCRYPTION_KEYS = [new_key, *old_keys]
    call_command("reencrypt_pii", batch_size=1, stdout=open("/dev/null", "w"))  # noqa: SIM115
    settings.ATHENA_FIELD_ENCRYPTION_KEYS = [new_key]  # old key retired
    crypto.reset_key_cache()
    reloaded = User.objects.get(pk=user.pk)
    assert (reloaded.email, reloaded.display_name) == ("rotate@example.org", "Rota Tion")
    assert reloaded.useravatar.image.startswith(b"\x89PNG")
    assert all(isinstance(e.changes, dict) for e in AuditEvent.objects.all())


def test_reencrypt_is_idempotent(make_user, capsys):
    make_user()
    call_command("reencrypt_pii")
    call_command("reencrypt_pii")
    assert "athena_user: re-encrypted" in capsys.readouterr().out


def test_hmac_key_change_then_rebuild_restores_lookups(settings, make_user, restore_keys):
    import base64

    user = make_user(email="idx@example.org", name="Index Me")
    settings.ATHENA_SEARCH_HMAC_KEY = base64.urlsafe_b64encode(b"n" * 32).decode()
    crypto.reset_key_cache()
    assert find_user_by_email("idx@example.org") is None  # stale index
    call_command("rebuild_blind_indexes", stdout=open("/dev/null", "w"))  # noqa: SIM115
    assert find_user_by_email("idx@example.org") == user
    assert search_users("index") == [user]
