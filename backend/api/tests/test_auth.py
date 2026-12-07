"""Sign-up, sign-in, sign-out, CSRF, rate limits and lockout, through HTTP."""

from __future__ import annotations

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from accounts.models import LoginLockout, Role, User
from conftest import PASSWORD

from .conftest import API

pytestmark = pytest.mark.django_db
STRONG = "a-long-and-unusual-passphrase-9"


def signup(client, email="first@example.org", password=STRONG, name="Ada Lovelace", **extra):
    return client.post(
        f"{API}/auth/signup", {"email": email, "password": password, "name": name, **extra}
    )


def login(client, email, password=PASSWORD):
    return client.post(f"{API}/auth/login", {"email": email, "password": password})


def csrf_token(client) -> str:
    response = client.get(f"{API}/auth/csrf")
    assert response.status_code == 200
    token = response.json()["csrf_token"]
    assert client.cookies["csrftoken"].value
    return token


# --- sign-up --------------------------------------------------------------------------


def test_first_signup_becomes_admin_and_is_signed_in(anon):
    response = signup(anon)
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "admin"
    assert body["permissions"] == {
        "can_create_cases": True,
        "can_edit_cases": True,
        "can_delete_cases": True,
        "is_admin": True,
    }
    assert body["email"] == "first@example.org"
    assert body["id"].startswith("U") and len(body["id"]) == 11
    assert anon.get(f"{API}/auth/me").json()["id"] == body["id"]


def test_later_signups_are_readers(anon):
    signup(anon)
    second = signup(APIClient(), email="second@example.org")
    assert second.status_code == 201
    assert second.json()["role"] == "reader"
    assert second.json()["permissions"]["can_create_cases"] is False


def test_signup_normalises_email_domain(anon):
    response = signup(anon, email="  Mixed@Example.ORG ")
    assert response.json()["email"] == "Mixed@example.org"


def test_duplicate_email_conflicts_case_insensitively(anon):
    signup(anon, email="dup@example.org")
    response = signup(APIClient(), email="DUP@example.org")
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


@pytest.mark.parametrize(
    "email",
    [
        "not-an-email",
        "a@",
        "@example.org",
        "a b@example.org",
        "a@exa mple.org",
        "x" * 300 + "@e.org",
    ],
)
def test_signup_rejects_invalid_email(anon, email):
    response = signup(anon, email=email)
    assert response.status_code == 400
    assert "email" in response.json()["field_errors"]
    assert not User.objects.exists()


@pytest.mark.parametrize("password", ["short", "password1234", "123456789012345"])
def test_signup_rejects_weak_password(anon, password):
    response = signup(anon, password=password)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid"
    assert "password" in response.json()["field_errors"]


def test_signup_rejects_overlong_password(anon):
    response = signup(anon, password="x" * 2000)
    assert response.status_code == 400
    assert "password" in response.json()["field_errors"]


def test_signup_rejects_missing_fields(anon):
    response = anon.post(f"{API}/auth/signup", {})
    assert response.status_code == 400
    assert set(response.json()["field_errors"]) == {"email", "password", "name"}


def test_signup_rejects_unknown_fields_such_as_role(anon):
    response = signup(anon, role="admin")
    assert response.status_code == 400
    assert response.json()["field_errors"] == {"role": ["Unknown field."]}


@pytest.mark.parametrize("bad", [None, ["a@b.org"], {"x": 1}, True])
def test_signup_rejects_non_string_email(anon, bad):
    response = signup(anon, email=bad)
    assert response.status_code == 400


def test_signup_rejects_nul_bytes(anon):
    response = signup(anon, email="a\x00b@example.org")
    assert response.status_code == 400


def test_signup_name_markup_is_stored_as_plain_text(anon):
    response = signup(anon, name="<script>alert(1)</script>")
    assert response.status_code == 201
    # Stored verbatim as text; JSON output is escaped by the renderer and the
    # UI renders text, never HTML.
    assert response.json()["name"] == "<script>alert(1)</script>"


def test_signup_rejects_form_encoded_body(anon):
    response = anon.post(
        f"{API}/auth/signup",
        "email=a%40b.org&password=x&name=y",
        content_type="application/x-www-form-urlencoded",
    )
    assert response.status_code == 415
    assert response.json()["code"] == "unsupported_media_type"


def test_signup_rejects_malformed_json(anon):
    response = anon.post(f"{API}/auth/signup", "{not json", content_type="application/json")
    assert response.status_code == 400
    assert response.json()["code"] == "malformed_request"


# --- CSRF -----------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["auth/signup", "auth/login", "auth/logout"])
def test_auth_posts_require_csrf_token(csrf_client, path):
    response = csrf_client.post(f"{API}/{path}", {"email": "a@example.org", "password": STRONG})
    assert response.status_code == 403
    assert response.json()["code"] == "csrf_failed"


def test_signup_and_session_writes_succeed_with_csrf_token(csrf_client):
    token = csrf_token(csrf_client)
    response = csrf_client.post(
        f"{API}/auth/signup",
        {"email": "a@example.org", "password": STRONG, "name": "A"},
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 201
    # Login rotates the CSRF token; the old one must no longer work.
    refused = csrf_client.post(f"{API}/cases", {"title": "x"}, HTTP_X_CSRFTOKEN=token)
    assert refused.status_code == 403
    fresh = csrf_client.cookies["csrftoken"].value
    created = csrf_client.post(f"{API}/cases", {"title": "x"}, HTTP_X_CSRFTOKEN=fresh)
    assert created.status_code == 201


def test_signed_in_write_without_csrf_is_refused(csrf_client, admin):
    csrf_client.force_login(admin)
    response = csrf_client.post(f"{API}/cases", {"title": "x"})
    assert response.status_code == 403


def test_csrf_endpoint_needs_no_session(anon):
    response = anon.get(f"{API}/auth/csrf")
    assert response.status_code == 200
    assert len(response.json()["csrf_token"]) >= 32


# --- sign-in --------------------------------------------------------------------------


def test_login_succeeds_and_rotates_session(anon, make_user):
    user = make_user(email="nurse@example.org")
    anon.get(f"{API}/auth/csrf")
    anon.cookies["sessionid"] = "attacker-chosen-session-id"
    response = login(anon, "nurse@example.org")
    assert response.status_code == 200
    assert response.json()["id"] == user.public_id
    assert anon.cookies["sessionid"].value != "attacker-chosen-session-id"
    assert anon.get(f"{API}/auth/me").status_code == 200


def test_login_is_case_insensitive_on_domain(anon, make_user):
    make_user(email="nurse@example.org")
    assert login(anon, "nurse@EXAMPLE.org").status_code == 200


def test_wrong_password_and_unknown_email_look_identical(anon, make_user):
    make_user(email="nurse@example.org")
    wrong = login(anon, "nurse@example.org", "wrong-password-123")
    unknown = login(anon, "nobody@example.org", "wrong-password-123")
    assert wrong.status_code == unknown.status_code == 400
    assert (
        wrong.json()
        == unknown.json()
        == {
            "code": "invalid_credentials",
            "message": "Email or password is incorrect.",
        }
    )


def test_deactivated_user_cannot_sign_in(anon, make_user):
    make_user(email="gone@example.org", is_active=False)
    response = login(anon, "gone@example.org")
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_credentials"


def test_login_with_malformed_email_is_a_field_error(anon):
    response = login(anon, "not an email")
    assert response.status_code == 400
    assert "email" in response.json()["field_errors"]


def test_login_requires_both_fields(anon):
    response = anon.post(f"{API}/auth/login", {"email": "a@example.org"})
    assert response.status_code == 400
    assert "password" in response.json()["field_errors"]


def test_sql_injection_attempt_in_login_is_inert(anon, make_user):
    make_user(email="nurse@example.org")
    response = login(anon, "nurse@example.org' OR '1'='1", "' OR '1'='1")
    assert response.status_code == 400
    assert anon.get(f"{API}/auth/me").status_code == 401


# --- lockout and throttling -----------------------------------------------------------


@override_settings(ATHENA_LOGIN_MAX_FAILURES=3)
def test_account_locks_after_repeated_failures(anon, make_user):
    make_user(email="nurse@example.org")
    for _ in range(2):
        assert login(anon, "nurse@example.org", "wrong-password-123").status_code == 400
    locked = login(anon, "nurse@example.org", "wrong-password-123")
    assert locked.status_code == 429
    assert locked.json()["code"] == "locked_out"
    assert int(locked["Retry-After"]) > 0
    # Even the right password is refused while locked.
    assert login(anon, "nurse@example.org").status_code == 429


@override_settings(ATHENA_LOGIN_MAX_FAILURES=2)
def test_lockout_applies_to_unknown_emails_too(anon):
    login(anon, "nobody@example.org", "wrong-password-123")
    assert login(anon, "nobody@example.org", "wrong-password-123").status_code == 429


@override_settings(ATHENA_LOGIN_MAX_FAILURES=3)
def test_successful_login_clears_failures(anon, make_user):
    make_user(email="nurse@example.org")
    login(anon, "nurse@example.org", "wrong-password-123")
    login(anon, "nurse@example.org", "wrong-password-123")
    assert login(anon, "nurse@example.org").status_code == 200
    assert not LoginLockout.objects.exists()


def test_lockout_table_holds_no_email(anon):
    login(anon, "secret.person@example.org", "wrong-password-123")
    row = LoginLockout.objects.get()
    assert "secret" not in row.key and len(row.key) == 64


def test_login_rate_limit_per_client(anon, settings):
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "login": "2/min",
        },
    }
    from rest_framework.throttling import ScopedRateThrottle

    original = ScopedRateThrottle.THROTTLE_RATES
    ScopedRateThrottle.THROTTLE_RATES = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    try:
        for i in range(2):
            login(anon, f"user{i}@example.org", "wrong-password-123")
        response = login(anon, "user9@example.org", "wrong-password-123")
    finally:
        ScopedRateThrottle.THROTTLE_RATES = original
    assert response.status_code == 429
    assert response.json()["code"] == "throttled"
    assert "Retry-After" in response


# --- me and sign-out ------------------------------------------------------------------


def test_me_requires_sign_in(anon):
    response = anon.get(f"{API}/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "not_authenticated"
    assert "WWW-Authenticate" in response


def test_me_reports_role_permissions(as_creator, creator):
    body = as_creator.get(f"{API}/auth/me").json()
    assert body["role"] == Role.CREATOR
    assert body["permissions"]["can_create_cases"] is True
    assert body["permissions"]["can_delete_cases"] is False
    assert body["has_avatar"] is False and body["avatar_version"] is None


def test_logout_ends_session(anon, make_user):
    make_user(email="nurse@example.org")
    login(anon, "nurse@example.org")
    assert anon.post(f"{API}/auth/logout").status_code == 204
    assert anon.get(f"{API}/auth/me").status_code == 401


def test_logout_when_signed_out_is_harmless(anon):
    assert anon.post(f"{API}/auth/logout").status_code == 204


def test_deactivated_session_is_refused_immediately(as_reader, reader, admin):
    User.objects.filter(pk=reader.pk).update(is_active=False)
    response = as_reader.get(f"{API}/auth/me")
    assert response.status_code in (401, 403)


def test_session_cookie_flags(anon, make_user, settings):
    make_user(email="nurse@example.org")
    response = login(anon, "nurse@example.org")
    cookie = response.cookies["sessionid"]
    assert cookie["httponly"]
    assert cookie["samesite"] == "Lax"
    assert cookie["secure"]
