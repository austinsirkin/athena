"""Minimal public API endpoint proving DRF is wired up."""

from django.conf import settings
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


@api_view(["GET"])
@permission_classes([AllowAny])
def meta(request: Request) -> Response:
    return Response({"name": "Athena", "version": settings.ATHENA_VERSION})
