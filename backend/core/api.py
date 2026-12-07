"""Minimal public API endpoint proving DRF is wired up."""

from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


@extend_schema(
    summary="Application name and version",
    responses=inline_serializer(
        "Meta", {"name": serializers.CharField(), "version": serializers.CharField()}
    ),
    tags=["meta"],
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def meta(request: Request) -> Response:
    return Response({"name": "Athena", "version": settings.ATHENA_VERSION})
