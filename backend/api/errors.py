"""One error shape for every API failure.

Every error response body is ``{"code", "message", "field_errors"?}``:
``code`` is stable and machine-readable, ``message`` is safe to show to the
user, and ``field_errors`` maps form fields to messages. Domain errors from
the service layer map to 400/403/404/409; DRF's own errors keep their status.
Unexpected exceptions become a generic 500 with no internals, and are logged
without request bodies (which may hold PII).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework import status
from rest_framework.response import Response

from core.exceptions import AthenaError, Conflict, NotFound, PermissionDenied, ValidationFailed

logger = logging.getLogger("athena.api")

DOMAIN_STATUS: dict[type[AthenaError], int] = {
    ValidationFailed: status.HTTP_400_BAD_REQUEST,
    PermissionDenied: status.HTTP_403_FORBIDDEN,
    NotFound: status.HTTP_404_NOT_FOUND,
    Conflict: status.HTTP_409_CONFLICT,
}

DRF_CODES: dict[type[drf.APIException], str] = {
    drf.NotAuthenticated: "not_authenticated",
    drf.AuthenticationFailed: "not_authenticated",
    drf.PermissionDenied: "permission_denied",
    drf.NotFound: "not_found",
    drf.MethodNotAllowed: "method_not_allowed",
    drf.NotAcceptable: "not_acceptable",
    drf.UnsupportedMediaType: "unsupported_media_type",
    drf.ParseError: "malformed_request",
    drf.Throttled: "throttled",
    drf.ValidationError: "invalid",
}


def error_body(code: str, message: str, field_errors: Mapping | None = None) -> dict:
    body: dict = {"code": code, "message": message}
    if field_errors:
        body["field_errors"] = {str(k): [str(m) for m in v] for k, v in field_errors.items()}
    return body


def status_for(exc: AthenaError) -> int:
    for cls in type(exc).__mro__:
        if cls in DOMAIN_STATUS:
            return DOMAIN_STATUS[cls]
    return status.HTTP_400_BAD_REQUEST


def flatten_field_errors(detail: object, prefix: str = "") -> dict[str, list[str]]:
    """DRF validation detail (nested dicts/lists) -> {"a.b": ["msg", ...]}."""
    out: dict[str, list[str]] = {}
    if isinstance(detail, Mapping):
        for key, value in detail.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            for field, messages in flatten_field_errors(value, name).items():
                out.setdefault(field, []).extend(messages)
    elif isinstance(detail, list):
        for index, item in enumerate(detail):
            if isinstance(item, Mapping | list):
                name = f"{prefix}.{index}" if prefix else str(index)
                for field, messages in flatten_field_errors(item, name).items():
                    out.setdefault(field, []).extend(messages)
            else:
                out.setdefault(prefix or "non_field_errors", []).append(str(item))
    else:
        out.setdefault(prefix or "non_field_errors", []).append(str(detail))
    return out


def domain_response(exc: AthenaError) -> Response:
    field_errors = getattr(exc, "field_errors", None)
    return Response(error_body(exc.code, exc.message, field_errors), status=status_for(exc))


def drf_response(exc: drf.APIException) -> Response:
    code = next((c for cls, c in DRF_CODES.items() if isinstance(exc, cls)), "error")
    headers = {}
    if isinstance(exc, drf.Throttled) and exc.wait is not None:
        headers["Retry-After"] = str(int(exc.wait + 0.999))
    if isinstance(exc, drf.ValidationError):
        body = error_body(code, "The submitted data is invalid.", flatten_field_errors(exc.detail))
    else:
        detail = exc.detail if isinstance(exc.detail, str) else exc.default_detail
        body = error_body(getattr(exc, "athena_code", None) or code, str(detail))
    auth_header = getattr(exc, "auth_header", None)
    if auth_header:
        headers["WWW-Authenticate"] = auth_header
    return Response(body, status=exc.status_code, headers=headers)


def exception_handler(exc: Exception, context: dict) -> Response | None:
    """DRF ``EXCEPTION_HANDLER``: map every failure to the shared shape."""
    if isinstance(exc, AthenaError):
        return domain_response(exc)
    if isinstance(exc, Http404):
        exc = drf.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = drf.PermissionDenied()
    if isinstance(exc, drf.APIException):
        return drf_response(exc)
    view = context.get("view")
    logger.exception(
        "Unhandled API error in %s (%s)",
        type(view).__name__ if view else "unknown view",
        type(exc).__name__,
    )
    return Response(
        error_body("server_error", "Something went wrong. Please try again."),
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
