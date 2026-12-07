"""Shared plumbing for API views: thin views that parse, call one service
function with the freshly loaded actor, and render."""

from __future__ import annotations

from collections.abc import Iterable

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from ..permissions import ActiveUser
from ..serializers import ErrorSerializer

ERROR_DESCRIPTIONS = {
    400: "Invalid input (see field_errors).",
    401: "Not signed in.",
    403: "Signed in but not allowed (role too low, deactivated, or CSRF failure).",
    404: "No such record.",
    409: "Conflict: duplicate, stale version (code stale_version), or a rule such as last_admin.",
    429: "Too many requests (code throttled or locked_out); see Retry-After.",
}


def docs(
    *,
    summary: str,
    request=None,
    responses: dict | None = None,
    errors: Iterable[int] = (401, 403),
    parameters: list[OpenApiParameter] | None = None,
    tags: list[str] | None = None,
    operation_id: str | None = None,
):
    """``extend_schema`` with the shared error body attached to each status."""
    all_responses = dict(responses or {})
    for code in errors:
        all_responses[code] = OpenApiResponse(ErrorSerializer, description=ERROR_DESCRIPTIONS[code])
    return extend_schema(
        summary=summary,
        request=request,
        responses=all_responses,
        parameters=parameters or [],
        tags=tags,
        operation_id=operation_id,
    )


def query_param(name: str, description: str, *, many: bool = False, type_=str):
    return OpenApiParameter(
        name, type_, OpenApiParameter.QUERY, required=False, many=many, description=description
    )


def query_int(request: Request, name: str, default: int, *, low: int, high: int) -> int:
    """Lenient integer query parameter: bad values fall back to ``default``."""
    raw = request.query_params.get(name)
    try:
        value = int(raw) if raw is not None else default
    except ValueError:
        return default
    return max(low, min(value, high))


def query_bool(request: Request, name: str) -> bool:
    return request.query_params.get(name, "").strip().lower() in ("1", "true", "yes")


def validated(serializer_class, request: Request) -> dict:
    """Check JSON types/sizes; raise DRF ``ValidationError`` (-> 400)."""
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def render(serializer_class, data, *, status: int = 200) -> Response:
    return Response(serializer_class(data).data, status=status)


def results(serializer_class, items: list) -> Response:
    return Response(serializer_class({"results": items}).data)


class AthenaView(APIView):
    """Signed-in, active users. ``write_permission`` (if set) applies to
    POST/PUT/PATCH/DELETE on top of the base check."""

    permission_classes = [ActiveUser]
    write_permission: type | None = None

    def get_permissions(self):
        perms = [p() for p in self.permission_classes]
        if self.write_permission and self.request.method not in ("GET", "HEAD", "OPTIONS"):
            perms.append(self.write_permission())
        return perms

    def actor(self) -> User:
        return self.request.athena_actor
