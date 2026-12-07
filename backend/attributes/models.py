"""Custom fields (EAV): Admin-defined attributes on cases, users and projects.

An ``AttributeDefinition`` says "cases have a field called Priority, of type
choice, with options Low/Medium/High". Values live in one table per entity
type (``CaseAttributeValue`` etc., defined in each entity's app) so every
value row has a real foreign key, cascades correctly and is indexed per
entity.

Case and project values are stored in typed columns (exactly one non-null,
enforced by a CHECK constraint) so they can be searched and range-filtered.
User values are PII and are stored encrypted (``EncryptedAttributeValue``).
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Upper

from core.entities import EntityType
from core.fields import EncryptedJSONField
from core.ids import new_attribute_id

KEY_VALIDATOR = RegexValidator(
    r"^[a-z][a-z0-9_]{0,49}$", "Use lowercase letters, digits and underscores."
)


class DataType(models.TextChoices):
    TEXT = "text", "Short text"
    LONG_TEXT = "long_text", "Long text"
    NUMBER = "number", "Number"
    BOOLEAN = "boolean", "Yes / no"
    DATE = "date", "Date"
    DATETIME = "datetime", "Date and time"
    CHOICE = "choice", "Choice"


# The typed column each data type is stored in.
VALUE_COLUMN = {
    DataType.TEXT: "value_text",
    DataType.LONG_TEXT: "value_text",
    DataType.CHOICE: "value_text",
    DataType.NUMBER: "value_number",
    DataType.BOOLEAN: "value_bool",
    DataType.DATE: "value_date",
    DataType.DATETIME: "value_datetime",
}
VALUE_COLUMNS = ("value_text", "value_number", "value_bool", "value_date", "value_datetime")


class AttributeDefinition(models.Model):
    public_id = models.CharField(
        max_length=11, unique=True, editable=False, default=new_attribute_id
    )
    entity_type = models.CharField(max_length=10, choices=EntityType.choices)
    key = models.CharField(max_length=50, validators=[KEY_VALIDATOR])
    label = models.CharField(max_length=100)
    help_text = models.CharField(max_length=300, blank=True, default="")
    data_type = models.CharField(max_length=10, choices=DataType.choices)
    choices = ArrayField(models.CharField(max_length=100), default=list, blank=True)
    is_required = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "athena_attribute_definition"
        ordering = ["entity_type", "position", "label"]
        constraints = [
            models.UniqueConstraint("entity_type", "key", name="attribute_key_unique_per_entity"),
            models.CheckConstraint(
                condition=Q(entity_type__in=EntityType.values), name="attribute_entity_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(data_type__in=DataType.values), name="attribute_data_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(key__regex=r"^[a-z][a-z0-9_]{0,49}$"), name="attribute_key_format"
            ),
            # Choice fields need options; other types must not have any.
            models.CheckConstraint(
                condition=(Q(data_type=DataType.CHOICE) & ~Q(choices=[]))
                | (~Q(data_type=DataType.CHOICE) & Q(choices=[])),
                name="attribute_choices_match_type",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.entity_type}.{self.key}"


class AbstractAttributeValue(models.Model):
    """Base for value rows; subclasses add ``entity`` and the storage columns."""

    definition = models.ForeignKey(AttributeDefinition, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def _exactly_one_value_column() -> Q:
    condition = Q()
    for column in VALUE_COLUMNS:
        term = Q(**{f"{column}__isnull": False})
        for other in VALUE_COLUMNS:
            if other != column:
                term &= Q(**{f"{other}__isnull": True})
        condition |= term
    return condition


class TypedAttributeValue(AbstractAttributeValue):
    """Plaintext, typed storage: searchable and range-filterable."""

    # NULL (not "") marks "not this column": see the exactly-one CHECK below.
    value_text = models.TextField(null=True, blank=True, max_length=10000)  # noqa: DJ001
    value_number = models.DecimalField(null=True, blank=True, max_digits=30, decimal_places=10)
    value_bool = models.BooleanField(null=True, blank=True)
    value_date = models.DateField(null=True, blank=True)
    value_datetime = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    @classmethod
    def value_constraints(cls, prefix: str) -> list[models.BaseConstraint]:
        return [
            models.UniqueConstraint("entity", "definition", name=f"{prefix}_one_value_per_field"),
            models.CheckConstraint(
                condition=_exactly_one_value_column(), name=f"{prefix}_exactly_one_value"
            ),
        ]

    @classmethod
    def value_indexes(cls, prefix: str) -> list[models.Index]:
        return [
            # "Cases where Priority = High", "where Due date < X".
            models.Index(fields=["definition", "value_number"], name=f"{prefix}_def_number"),
            models.Index(fields=["definition", "value_date"], name=f"{prefix}_def_date"),
            models.Index(fields=["definition", "value_datetime"], name=f"{prefix}_def_datetime"),
            # Free-text search across every text value (search-as-you-type).
            GinIndex(OpClass(Upper("value_text"), name="gin_trgm_ops"), name=f"{prefix}_text_trgm"),
        ]


class EncryptedAttributeValue(AbstractAttributeValue):
    """Encrypted storage for PII. Not searchable or filterable in SQL."""

    value = EncryptedJSONField()

    class Meta:
        abstract = True

    @classmethod
    def value_constraints(cls, prefix: str) -> list[models.BaseConstraint]:
        return [
            models.UniqueConstraint("entity", "definition", name=f"{prefix}_one_value_per_field"),
        ]
