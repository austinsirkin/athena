"""CSRF helper and permission classes in isolation."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import AnonymousUser
from django.middleware.csrf import get_token
from django.test import RequestFactory
from rest_framework import exceptions
from rest_framework.request import Request

from accounts.models import Role, User
from api import permissions, security
from core.exceptions import PermissionDenied


def drf_request(django_request):
    return Request(django_request)


def test_csrf_missing_token_fails():
    request = RequestFactory().post("/x", {}, secure=True, HTTP_HOST="localhost")
    request._dont_enforce_csrf_checks = False
    assert security.csrf_failure_reason(drf_request(request))
    with pytest.raises(exceptions.PermissionDenied) as exc:
        security.enforce_csrf(drf_request(request))
    assert exc.value.athena_code == "csrf_failed"


def test_csrf_valid_token_passes():
    factory = RequestFactory()
    seed = factory.get("/")
    token = get_token(seed)
    request = factory.post(
        "/x",
        {},
        secure=True,
        HTTP_HOST="localhost",
        HTTP_X_CSRFTOKEN=token,
        HTTP_REFERER="https://localhost/",
    )
    request.COOKIES["csrftoken"] = seed.META["CSRF_COOKIE"]
    assert security.csrf_failure_reason(drf_request(request)) is None


def test_csrf_protected_skips_safe_methods():
    request = drf_request(RequestFactory().get("/x"))
    assert permissions.CsrfProtected().has_permission(request, None) is True


def test_active_user_rejects_anonymous():
    request = drf_request(RequestFactory().get("/x"))
    request.user = AnonymousUser()
    assert permissions.ActiveUser().has_permission(request, None) is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("role", "cls", "allowed"),
    [
        (Role.READER, permissions.ActiveUser, True),
        (Role.READER, permissions.CreatorOrAbove, False),
        (Role.CREATOR, permissions.CreatorOrAbove, True),
        (Role.CREATOR, permissions.AdminOnly, False),
        (Role.ADMIN, permissions.AdminOnly, True),
    ],
)
def test_role_permissions(make_user, role, cls, allowed):
    user = make_user(role)
    request = drf_request(RequestFactory().get("/x"))
    request.user = user
    if allowed:
        assert cls().has_permission(request, None) is True
        assert request.athena_actor.pk == user.pk
    else:
        with pytest.raises(PermissionDenied):
            cls().has_permission(request, None)


@pytest.mark.django_db
def test_permission_uses_fresh_role_not_session_copy(make_user):
    user = make_user(Role.ADMIN)
    make_user(Role.ADMIN)
    User.objects.filter(pk=user.pk).update(role=Role.READER)
    request = drf_request(RequestFactory().get("/x"))
    request.user = user  # stale object still says admin
    with pytest.raises(PermissionDenied):
        permissions.AdminOnly().has_permission(request, None)
