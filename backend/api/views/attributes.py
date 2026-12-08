"""Custom field definitions (EAV): Admins add fields to cases, users, projects."""

from __future__ import annotations

from rest_framework import status

from attributes import services as attr_services
from core.entities import EntityType

from ..permissions import AdminOnly
from ..presenters import attribute_definition_dict
from ..serializers import (
    AttributeDefinitionCreateSerializer,
    AttributeDefinitionListSerializer,
    AttributeDefinitionSerializer,
    AttributeDefinitionUpdateSerializer,
    AttributeRemovedSerializer,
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
        summary="Remove a custom field (Admin). Unused fields are deleted; fields that "
        "records hold values for are retired so the values and history are kept.",
        responses={200: AttributeRemovedSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def delete(self, request, public_id: str):
        outcome = attr_services.remove_definition(self.actor(), public_id)
        return render(AttributeRemovedSerializer, {"outcome": outcome})
