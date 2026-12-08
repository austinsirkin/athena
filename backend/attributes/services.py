"""Defining custom fields (Admins) and reading/writing their values."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from accounts.models import Role, User
from accounts.permissions import require_role
from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import Conflict, NotFound, ValidationFailed
from core.ids import is_valid_public_id
from core.registry import get_entity, parse_entity_type, touch, value_model
from core.text import clean_text

from .coercion import coerce, from_storable_json, to_storable_json
from .models import (
    VALUE_COLUMN,
    VALUE_COLUMNS,
    AttributeDefinition,
    DataType,
    EncryptedAttributeValue,
)

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,49}$")
MAX_CHOICES = 200
CHOICE_MAX_LENGTH = 100
# Minimum role to set custom field values on each kind of record.
EDIT_ROLE = {
    EntityType.CASE: Role.CREATOR,
    EntityType.USER: Role.ADMIN,
    EntityType.PROJECT: Role.ADMIN,
}
UPDATABLE = ("label", "help_text", "is_required", "is_active", "position", "choices")


# --- validation helpers -----------------------------------------------------------


def clean_key(raw: object) -> str:
    if not isinstance(raw, str) or not KEY_PATTERN.fullmatch(raw):
        raise ValidationFailed.for_field(
            "key", "Use 1-50 lowercase letters, digits or underscores, starting with a letter."
        )
    return raw


def clean_data_type(raw: object) -> DataType:
    try:
        return DataType(raw)
    except ValueError:
        raise ValidationFailed.for_field("data_type", "Unknown field type.") from None


def clean_choices(raw: object, data_type: str) -> list[str]:
    if data_type != DataType.CHOICE:
        if raw not in (None, [], ()):
            raise ValidationFailed.for_field("choices", "Only choice fields have options.")
        return []
    if not isinstance(raw, list | tuple) or not raw:
        raise ValidationFailed.for_field("choices", "Add at least one option.")
    if len(raw) > MAX_CHOICES:
        raise ValidationFailed.for_field("choices", f"At most {MAX_CHOICES} options.")
    options = [
        clean_text(c, field="choices", max_length=CHOICE_MAX_LENGTH, required=True) for c in raw
    ]
    if len({o.casefold() for o in options}) != len(options):
        raise ValidationFailed.for_field("choices", "Options must be unique.")
    return options


def clean_bool(field: str, raw: object) -> bool:
    if not isinstance(raw, bool):
        raise ValidationFailed.for_field(field, "Must be true or false.")
    return raw


def clean_position(raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 1_000_000:
        raise ValidationFailed.for_field("position", "Must be a whole number from 0.")
    return raw


def get_definition(public_id: object, *, for_update: bool = False) -> AttributeDefinition:
    if not is_valid_public_id(public_id, "attribute"):
        raise NotFound("No such field.")
    queryset = AttributeDefinition.objects
    if for_update:
        queryset = queryset.select_for_update()
    try:
        return queryset.get(public_id=public_id)
    except AttributeDefinition.DoesNotExist:
        raise NotFound("No such field.") from None


# --- definitions -------------------------------------------------------------------


@transaction.atomic
def define_attribute(
    actor: User,
    *,
    entity_type: object,
    key: object,
    label: object,
    data_type: object,
    choices: object = None,
    is_required: object = False,
    help_text: object = "",
    position: object = 0,
) -> AttributeDefinition:
    admin = require_role(actor, Role.ADMIN)
    kind = clean_data_type(data_type)
    definition = AttributeDefinition(
        entity_type=parse_entity_type(entity_type),
        key=clean_key(key),
        label=clean_text(label, field="label", max_length=100, required=True),
        help_text=clean_text(help_text, field="help_text", max_length=300),
        data_type=kind,
        choices=clean_choices(choices, kind),
        is_required=clean_bool("is_required", is_required),
        position=clean_position(position),
        created_by=admin,
    )
    try:
        with transaction.atomic():
            definition.save()
    except IntegrityError:
        raise Conflict("A field with this key already exists.", code="duplicate") from None
    return definition


def choices_in_use(definition: AttributeDefinition) -> set[str]:
    model = value_model(definition.entity_type)
    if issubclass(model, EncryptedAttributeValue):
        return {row.value for row in model.objects.filter(definition=definition)}
    return set(model.objects.filter(definition=definition).values_list("value_text", flat=True))


@transaction.atomic
def update_definition(
    actor: User, public_id: str, changes: Mapping[str, object]
) -> AttributeDefinition:
    """Key, type and record kind are fixed once created; everything else can change."""
    require_role(actor, Role.ADMIN)
    definition = get_definition(public_id, for_update=True)
    for field, raw in changes.items():
        if field not in UPDATABLE:
            raise ValidationFailed.for_field(field, "This property cannot be changed.")
        if field == "label":
            definition.label = clean_text(raw, field="label", max_length=100, required=True)
        elif field == "help_text":
            definition.help_text = clean_text(raw, field="help_text", max_length=300)
        elif field in ("is_required", "is_active"):
            setattr(definition, field, clean_bool(field, raw))
        elif field == "position":
            definition.position = clean_position(raw)
        elif field == "choices":
            definition.choices = clean_choices(raw, definition.data_type)
    if "choices" in changes:
        removed = choices_in_use(definition) - set(definition.choices)
        if removed:
            raise Conflict(
                "Some records still use options you removed; change them first.",
                code="choice_in_use",
            )
    definition.save()
    return definition


def usage_count(definition: AttributeDefinition) -> int:
    """How many records hold a value for ``definition`` (one value per record)."""
    return value_model(definition.entity_type).objects.filter(definition=definition).count()


def field_usage(actor: User, public_id: str) -> int:
    """Admins see how many records a field's removal would touch."""
    require_role(actor, Role.ADMIN)
    return usage_count(get_definition(public_id))


def in_use_message(definition: AttributeDefinition, count: int) -> str:
    noun = definition.entity_type if count == 1 else f"{definition.entity_type}s"
    verb = "holds" if count == 1 else "hold"
    return (
        f'{count} {noun} {verb} a value for "{definition.label}". Confirm to delete '
        "the field and those values."
    )


def clean_confirmation(raw: object) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ValidationFailed.for_field("confirm_records", "Must be a whole number from 0.")
    return raw


def locked_values(definition: AttributeDefinition) -> list:
    """Every stored value of ``definition``, locked until the transaction ends."""
    return list(
        value_model(definition.entity_type)
        .objects.select_for_update()
        .filter(definition=definition)
        .select_related("entity")
    )


def record_cleared(actor: User, definition: AttributeDefinition, row) -> None:
    """Note on the record's history that removing the field cleared its value."""
    record_event(
        entity_type=parse_entity_type(definition.entity_type),
        entity_public_id=row.entity.public_id,
        action=Action.ATTRIBUTE_CLEARED,
        actor=actor,
        entity_version=getattr(row.entity, "version", None),
        changes={
            "attributes": {definition.key: {"from": stored_value(row, definition), "to": None}},
            "field_removed": definition.label,
        },
    )


@transaction.atomic
def remove_definition(actor: User, public_id: str, *, confirm_records: object = None) -> int:
    """Delete a custom field (Admin) and return how many values went with it.

    A field no record has a value for is simply deleted. A field that records
    hold values for is deleted only when the caller confirms how many records
    that is (``confirm_records``), as the Admin saw it on the confirmation
    prompt; otherwise, or if the number changed since, nothing is deleted and
    ``Conflict("field_in_use")`` says how many records hold values. Each
    cleared value is recorded on its record's history. To hide a field but
    keep its values, retire it instead (``is_active = false``).
    """
    admin = require_role(actor, Role.ADMIN)
    confirmed = clean_confirmation(confirm_records)
    definition = get_definition(public_id, for_update=True)
    rows = locked_values(definition)
    if rows and confirmed != len(rows):
        raise Conflict(in_use_message(definition, len(rows)), code="field_in_use")
    for row in rows:
        record_cleared(admin, definition, row)
        row.delete()
    try:
        with transaction.atomic():
            definition.delete()
    except ProtectedError:
        # Someone filled the field in after we counted: ask again.
        raise Conflict(
            in_use_message(definition, usage_count(definition)), code="field_in_use"
        ) from None
    return len(rows)


def definitions_for(
    entity_type: object, *, include_inactive: bool = False
) -> list[AttributeDefinition]:
    queryset = AttributeDefinition.objects.filter(entity_type=parse_entity_type(entity_type))
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    return list(queryset)


# --- values ----------------------------------------------------------------------------


def stored_value(row, definition: AttributeDefinition) -> Any:
    if isinstance(row, EncryptedAttributeValue):
        return from_storable_json(definition.data_type, row.value)
    return getattr(row, VALUE_COLUMN[definition.data_type])


def store_value(row, definition: AttributeDefinition, value: Any) -> None:
    if isinstance(row, EncryptedAttributeValue):
        row.value = to_storable_json(definition.data_type, value)
        return
    for column in VALUE_COLUMNS:
        setattr(row, column, None)
    setattr(row, VALUE_COLUMN[definition.data_type], value)


def read_values(entity_type: object, entity) -> dict[str, Any]:
    """``{key: value}`` for every value set on ``entity`` (active fields only)."""
    model = value_model(parse_entity_type(entity_type))
    rows = model.objects.filter(entity=entity, definition__is_active=True).select_related(
        "definition"
    )
    return {row.definition.key: stored_value(row, row.definition) for row in rows}


def write_values(
    actor: User,
    entity_type: EntityType,
    entity,
    values: Mapping[str, Any],
    *,
    creating: bool = False,
) -> dict[str, dict]:
    """Validate and store values on a locked entity; return the audit diff.

    No permission checks: callers (case/project/user services) do those.
    With ``creating=True`` every required field must be supplied.
    """
    if not isinstance(values, Mapping):
        raise ValidationFailed.for_field("attributes", "Must be an object of field values.")
    definitions = {d.key: d for d in definitions_for(entity_type)}
    unknown = sorted(set(values) - set(definitions))
    if unknown:
        raise ValidationFailed(
            "Unknown fields.", field_errors={k: ["Unknown field."] for k in unknown}
        )
    if creating:
        missing = [k for k, d in definitions.items() if d.is_required and k not in values]
        if missing:
            raise ValidationFailed(
                "Required fields are missing.",
                field_errors={k: ["This field is required."] for k in missing},
            )
    model = value_model(entity_type)
    existing = {
        row.definition.key: row
        for row in model.objects.select_for_update()
        .filter(entity=entity)
        .select_related("definition")
    }
    changes: dict[str, dict] = {}
    for key, raw in values.items():
        definition = definitions[key]
        value = coerce(definition, raw)
        row = existing.get(key)
        old = stored_value(row, definition) if row else None
        if old == value:
            continue
        if value is None:
            row.delete()
        else:
            row = row or model(entity=entity, definition=definition)
            store_value(row, definition, value)
            row.updated_by = actor
            row.save()
        changes[key] = {"from": old, "to": value}
    return changes


@transaction.atomic
def set_attributes(
    actor: User, entity_type: object, entity_public_id: str, values: Mapping[str, Any]
) -> dict:
    """Public entry point: set/clear custom fields on one record."""
    kind = parse_entity_type(entity_type)
    fresh = require_role(actor, EDIT_ROLE[kind])
    entity = get_entity(kind, entity_public_id, for_update=True)
    changes = write_values(fresh, kind, entity, values)
    if changes:
        touch(entity, fresh)
        record_event(
            entity_type=kind,
            entity_public_id=entity.public_id,
            action=Action.ATTRIBUTE_SET,
            actor=fresh,
            entity_version=getattr(entity, "version", None),
            changes={"attributes": changes},
        )
    return changes
