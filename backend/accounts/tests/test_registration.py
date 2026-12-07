import pytest
from django.contrib.auth import authenticate

from accounts.models import Role, User
from accounts.services.registration import (
    create_user_record,
    normalize_email,
    register_user,
)
from audit.models import AuditEvent
from conftest import PASSWORD
from core.exceptions import Conflict, ValidationFailed


def register(email, name="Someone", password=PASSWORD):
    return register_user(email=email, password=password, display_name=name)


@pytest.mark.django_db
def test_first_user_becomes_admin_and_later_users_are_readers():
    first = register("first@example.org")
    second = register("second@example.org")
    assert first.role == Role.ADMIN
    assert second.role == Role.READER
    event = AuditEvent.objects.get(entity_public_id=first.public_id)
    assert event.changes == {"role": "admin", "first_user": True}


@pytest.mark.django_db
def test_registration_assigns_ids_hashes_password_and_indexes():
    user = register("New.Person@Example.ORG", name="  New   Person ")
    assert user.public_id.startswith("U") and len(user.public_id) == 11
    assert user.email == "New.Person@example.org"  # domain lowercased, local part kept
    assert user.display_name == "New Person"
    assert PASSWORD not in user.password
    assert user.check_password(PASSWORD)
    assert user.name_search_tokens


@pytest.mark.django_db
@pytest.mark.parametrize("variant", ["dup@example.org", "DUP@example.org", " dup@EXAMPLE.org "])
def test_duplicate_email_is_a_conflict_case_insensitively(variant):
    register("dup@example.org")
    with pytest.raises(Conflict) as exc:
        register(variant)
    assert exc.value.code == "email_taken"
    assert User.objects.count() == 1


@pytest.mark.parametrize(
    "email",
    [
        "",
        "   ",
        "no-at-sign",
        "a@b",
        "a@@example.org",
        "x@example.org\nBcc: victim@example.org",
        "x@example.org\x00",
        "' OR 1=1 --@example.org",
        "<script>@example.org",
        "a" * 250 + "@example.org",
        None,
        42,
        ["a@example.org"],
    ],
)
def test_invalid_emails_are_rejected(email):
    with pytest.raises(ValidationFailed) as exc:
        normalize_email(email)
    assert "email" in exc.value.field_errors


@pytest.mark.django_db
@pytest.mark.parametrize(
    "password",
    ["", "short", "password1234", "123456789012", None, 12345678901234, "x" * 1025],
)
def test_weak_or_invalid_passwords_are_rejected(password):
    with pytest.raises(ValidationFailed) as exc:
        register("weak@example.org", password=password)
    assert "password" in exc.value.field_errors
    assert not User.objects.exists()


@pytest.mark.django_db
def test_password_similar_to_email_is_rejected():
    with pytest.raises(ValidationFailed):
        register("averylongusername@example.org", password="averylongusername")


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["", "   ", "\x00\x01", "x" * 101])
def test_invalid_display_names_are_rejected(name):
    with pytest.raises(ValidationFailed) as exc:
        register("name@example.org", name=name)
    assert "display_name" in exc.value.field_errors


@pytest.mark.django_db
def test_failed_registration_leaves_no_partial_rows():
    with pytest.raises(ValidationFailed):
        register("first@example.org", password="weak")
    assert not User.objects.exists()
    assert not AuditEvent.objects.exists()
    assert register("first@example.org").role == Role.ADMIN


@pytest.mark.django_db
def test_login_by_email_is_case_insensitive_and_checks_password():
    user = register("login@example.org")
    assert authenticate(username="LOGIN@example.org", password=PASSWORD) == user
    assert authenticate(username="login@example.org", password="wrong-password-123") is None
    assert authenticate(username="nobody@example.org", password=PASSWORD) is None
    assert authenticate(username="", password=PASSWORD) is None


@pytest.mark.django_db
def test_deactivated_users_cannot_log_in(make_user):
    user = make_user(email="gone@example.org")
    User.objects.filter(pk=user.pk).update(is_active=False)
    assert authenticate(username="gone@example.org", password=PASSWORD) is None


@pytest.mark.django_db
def test_create_user_without_password_is_unusable():
    user = create_user_record(email="sso@example.org", password=None)
    assert not user.has_usable_password()
    assert user.display_name == "sso"


@pytest.mark.django_db
def test_manager_create_superuser_makes_an_admin():
    user = User.objects.create_superuser("root@example.org", PASSWORD)
    assert user.role == Role.ADMIN and user.is_superuser and user.is_staff
    assert User.objects.get_by_natural_key("ROOT@example.org") == user


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_signups_produce_exactly_one_admin():
    import threading

    from django.db import connection

    results, errors = [], []
    barrier = threading.Barrier(4)

    def worker(n):
        try:
            barrier.wait()
            results.append(register(f"racer{n}@example.org").role)
        except Exception as exc:  # noqa: BLE001 - surface any failure below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(results) == ["admin", "reader", "reader", "reader"]


def test_production_hashes_passwords_with_argon2id():
    from athena.settings import base

    assert base.PASSWORD_HASHERS[0] == "django.contrib.auth.hashers.Argon2PasswordHasher"


@pytest.mark.django_db
def test_argon2_hash_round_trip(settings):
    from athena.settings import base

    settings.PASSWORD_HASHERS = base.PASSWORD_HASHERS
    user = register("argon@example.org")
    assert user.password.startswith("argon2$argon2id$")
    assert authenticate(username="argon@example.org", password=PASSWORD) == user
