"""Look up the model behind an entity type without import cycles."""

from __future__ import annotations

from django.apps import apps
from django.db import models

from .entities import EntityType
from .exceptions import NotFound, ValidationFailed
from .ids import is_valid_public_id

_ENTITY_MODELS = {
    EntityType.CASE: "cases.Case",
    EntityType.USER: "accounts.User",
    EntityType.PROJECT: "projects.Project",
}
_TAGGING_MODELS = {
    EntityType.CASE: "cases.CaseTag",
    EntityType.USER: "accounts.UserTag",
    EntityType.PROJECT: "projects.ProjectTag",
}
_VALUE_MODELS = {
    EntityType.CASE: "cases.CaseAttributeValue",
    EntityType.USER: "accounts.UserAttributeValue",
    EntityType.PROJECT: "projects.ProjectAttributeValue",
}


def parse_entity_type(value: object) -> EntityType:
    try:
        return EntityType(value)
    except ValueError:
        raise ValidationFailed.for_field("entity_type", "Unknown record type.") from None


def entity_model(entity_type: str) -> type[models.Model]:
    return apps.get_model(_ENTITY_MODELS[parse_entity_type(entity_type)])


def tagging_model(entity_type: str) -> type[models.Model]:
    return apps.get_model(_TAGGING_MODELS[parse_entity_type(entity_type)])


def value_model(entity_type: str) -> type[models.Model]:
    return apps.get_model(_VALUE_MODELS[parse_entity_type(entity_type)])


def get_entity(entity_type: str, public_id: object, *, for_update: bool = False):
    """Fetch an entity by public id; ``NotFound`` for malformed or unknown ids."""
    model = entity_model(entity_type)
    kind = parse_entity_type(entity_type).value
    if not is_valid_public_id(public_id, kind):
        raise NotFound(f"No such {kind}.")
    queryset = model.objects.select_for_update() if for_update else model.objects
    try:
        return queryset.get(public_id=public_id)
    except model.DoesNotExist:
        raise NotFound(f"No such {kind}.") from None


def touch(entity, actor) -> None:
    """Record that ``actor`` changed ``entity`` (bump version where tracked)."""
    fields = ["updated_at"]
    if hasattr(entity, "version"):
        entity.version += 1
        fields.append("version")
    if hasattr(entity, "updated_by_id"):
        entity.updated_by = actor
        fields.append("updated_by")
    entity.save(update_fields=fields)
