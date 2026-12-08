"""CSRF enforcement for endpoints used before signing in.

DRF only checks CSRF for authenticated sessions. Sign-up, sign-in and
sign-out must be protected too (login CSRF lets an attacker sign a victim
into the attacker's account), so those views enforce it explicitly.
"""

from __future__ import annotations

from django.middleware.csrf import CsrfViewMiddleware
from rest_framework import exceptions


class _CsrfCheck(CsrfViewMiddleware):
    def _reject(self, request, reason):
        return reason


def _no_response(request):  # pragma: no cover - never called by process_view
    return None


def csrf_failure_reason(request) -> str | None:
    """Run Django's CSRF check on a request; return the failure reason or None.

    Runs on the underlying Django request so that a body the API does not
    accept (a cross-site form post) fails the CSRF check rather than parsing.
    """
    django_request = getattr(request, "_request", request)
    check = _CsrfCheck(_no_response)
    check.process_request(django_request)
    return check.process_view(django_request, None, (), {})


def enforce_csrf(request) -> None:
    reason = csrf_failure_reason(request)
    if reason:
        exc = exceptions.PermissionDenied(
            "Your session's security token is missing or out of date. Reload and try again."
        )
        exc.athena_code = "csrf_failed"
        raise exc
