"""Custom field definitions (EAV): Admins add fields to cases, users, projects."""

from __future__ import annotations

from rest_framework import status

from attributes import services as attr_services
from core.entities import EntityType
from core.exceptions import ValidationFailed

from ..permissions import AdminOnly
from ..presenters import attribute_definition_dict
from ..serializers import (
    AttributeDefinitionCreateSerializer,
    AttributeDefinitionListSerializer,
    AttributeDefinitionSerializer,
    AttributeDefinitionUpdateSerializer,
    AttributeRemovedSerializer,
    AttributeUsageSerializer,
)
from .base import AthenaView, docs, query_bool, query_param, render, results, validated

TAGS = ["custom fields"]


class AttributesView(AthenaView):
    write_permission = AdminOnly

    @docs(
        operation_id="attributes_list",
        summary="Custom field definitions, for one record type or all",
        parameters=[
            query_param("entity", "case, user or project."),
            query_param("include_inactive", "true to include retired fields."),
        ],
        responses={200: AttributeDefinitionListSerializer},
        errors=(400, 401, 403),
        tags=TAGS,
    )
    def get(self, request):
        entity = request.query_params.get("entity")
        include_inactive = query_bool(request, "include_inactive")
        kinds = [entity] if entity else list(EntityType)
        found = [
            d
            for kind in kinds
            for d in attr_services.definitions_for(kind, include_inactive=include_inactive)
        ]
        return results(
            AttributeDefinitionListSerializer, [attribute_definition_dict(d) for d in found]
        )

    @docs(
        summary="Add a custom field (Admin). Key, type and record type are fixed once created.",
        request=AttributeDefinitionCreateSerializer,
        responses={201: AttributeDefinitionSerializer},
        errors=(400, 401, 403, 409),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(AttributeDefinitionCreateSerializer, request)
        definition = attr_services.define_attribute(self.actor(), **data)
        return render(
            AttributeDefinitionSerializer,
            attribute_definition_dict(definition),
            status=status.HTTP_201_CREATED,
        )


class AttributeDetailView(AthenaView):
    write_permission = AdminOnly

    @docs(
        summary="One custom field definition",
        responses={200: AttributeDefinitionSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        definition = attr_services.get_definition(public_id)
        return render(AttributeDefinitionSerializer, attribute_definition_dict(definition))

    @docs(
        summary="Change a custom field's label, help, options, required flag, order or "
        "active flag (Admin)",
        request=AttributeDefinitionUpdateSerializer,
        responses={200: AttributeDefinitionSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = validated(AttributeDefinitionUpdateSerializer, request)
        definition = attr_services.update_definition(self.actor(), public_id, data)
        return render(AttributeDefinitionSerializer, attribute_definition_dict(definition))

    @docs(
        summary="Delete a custom field (Admin). If records hold values for it, send "
        "confirm_records with their number (from the usage endpoint) to delete the values "
        "too; otherwise 409 field_in_use says how many there are.",
        parameters=[
            query_param(
                "confirm_records",
                "How many records' values you agree to delete (as shown to the Admin).",
                type_=int,
            )
        ],
        responses={200: AttributeRemovedSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def delete(self, request, public_id: str):
        values_deleted = attr_services.remove_definition(
            self.actor(),
            public_id,
            confirm_records=confirmation(request.query_params.get("confirm_records")),
        )
        return render(AttributeRemovedSerializer, {"values_deleted": values_deleted})


class AttributeUsageView(AthenaView):
    permission_classes = [AdminOnly]

    @docs(
        summary="How many records hold a value for a custom field (Admin), before removing it",
        responses={200: AttributeUsageSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        records = attr_services.field_usage(self.actor(), public_id)
        return render(AttributeUsageSerializer, {"records": records})


def confirmation(raw: str | None) -> int | None:
    """``confirm_records`` from the query string; anything but digits is a 400."""
    if raw is None or raw == "":
        return None
    if not raw.isascii() or not raw.isdigit() or len(raw) > 9:
        raise ValidationFailed.for_field("confirm_records", "Must be a whole number from 0.")
    return int(raw)
