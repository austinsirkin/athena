"""Tags: the shared labelling system for cases, users and projects.

A ``Tag`` optionally belongs to a ``TagCategory``. Categories are how Admins
build structure on top of plain labels:

* ``is_exclusive``: an entity can carry at most one tag of the category at a
  time. An exclusive category whose tags are ordered by ``position`` is a
  workflow: e.g. category "Review" with tags "Triage" -> "Clinical review" ->
  "Approved". Admins choose every name.
* ``is_restricted``: only Admins may create tags in it or apply them.
* ``applies_to_*``: which kinds of record may carry its tags.

Exclusivity is enforced by the database, not just by code: each tagging row
copies its category into ``exclusive_category`` when the category is
exclusive, and a unique constraint on (entity, exclusive_category) makes a
second tag of the same exclusive category impossible.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower, Upper

from core.entities import EntityType
from core.ids import new_tag_category_id, new_tag_id

COLOR_VALIDATOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a hex colour like #0B7A75.")
DEFAULT_COLOR = "#5B6770"


class TagCategory(models.Model):
    public_id = models.CharField(
        max_length=11, unique=True, editable=False, default=new_tag_category_id
    )
    name = models.CharField(max_length=60)
    description = models.TextField(blank=True, default="", max_length=2000)
    is_exclusive = models.BooleanField(default=False)
    is_restricted = models.BooleanField(default=False)
    applies_to_cases = models.BooleanField(default=True)
    applies_to_users = models.BooleanField(default=True)
    applies_to_projects = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "athena_tag_category"
        ordering = ["position", "name"]
        verbose_name_plural = "tag categories"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="tag_category_name_ci_unique"),
        ]

    def __str__(self) -> str:
        return str(self.name)

    def applies_to(self, entity_type: str) -> bool:
        return {
            EntityType.CASE: self.applies_to_cases,
            EntityType.USER: self.applies_to_users,
            EntityType.PROJECT: self.applies_to_projects,
        }.get(entity_type, False)


class Tag(models.Model):
    public_id = models.CharField(max_length=11, unique=True, editable=False, default=new_tag_id)
    category = models.ForeignKey(
        TagCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="tags"
    )
    name = models.CharField(max_length=60)
    description = models.TextField(blank=True, default="", max_length=2000)
    color = models.CharField(max_length=7, default=DEFAULT_COLOR, validators=[COLOR_VALIDATOR])
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    # For a review step: only Admins may move a case into it. A workflow's
    # last step always needs an Admin, whatever this says (cases.review).
    requires_admin = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "athena_tag"
        ordering = ["category__position", "position", "name"]
        constraints = [
            # One "Urgent" per category, and one uncategorised "Urgent".
            # Case-insensitive: one "Urgent" per category and one
            # uncategorised "Urgent" (NULL categories compare equal).
            models.UniqueConstraint(
                "category",
                Lower("name"),
                name="tag_unique_name_per_category",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=models.Q(color__regex=r"^#[0-9a-fA-F]{6}$"),
                name="tag_color_is_hex",
            ),
        ]
        indexes = [
            # Type-ahead tag pickers: prefix + fragment search on the name.
            models.Index(OpClass(Upper("name"), name="text_pattern_ops"), name="tag_name_prefix"),
            GinIndex(OpClass(Upper("name"), name="gin_trgm_ops"), name="tag_name_trgm"),
        ]

    def __str__(self) -> str:
        return f"{self.category}: {self.name}" if self.category_id else str(self.name)


class AbstractTagging(models.Model):
    """Through-table base: one row per (entity, tag). Concrete subclasses add
    the ``entity`` foreign key and the constraints that name it."""

    tag = models.ForeignKey(Tag, on_delete=models.PROTECT, related_name="+")
    # Copy of tag.category_id when that category is exclusive, else NULL.
    exclusive_category = models.ForeignKey(
        TagCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tagged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    tagged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    @classmethod
    def tagging_constraints(cls, prefix: str) -> list[models.BaseConstraint]:
        return [
            models.UniqueConstraint("entity", "tag", name=f"{prefix}_tag_once"),
            # NULLs are distinct, so only exclusive categories are limited.
            models.UniqueConstraint(
                "entity", "exclusive_category", name=f"{prefix}_one_tag_per_exclusive_category"
            ),
        ]

    @classmethod
    def tagging_indexes(cls, prefix: str) -> list[models.Index]:
        # (entity, tag) is covered by the unique constraint; search by tag
        # needs the reverse direction.
        return [models.Index(fields=["tag", "entity"], name=f"{prefix}_tag_entity")]
