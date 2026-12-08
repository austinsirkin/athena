"""Cases: the core record. Case content is not PII and stays plaintext so it
can be searched with trigram indexes as the user types."""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models
from django.db.models.functions import Upper

from attributes.models import TypedAttributeValue
from core.ids import new_case_id
from tagging.models import AbstractTagging

TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 20000


class Case(models.Model):
    public_id = models.CharField(max_length=11, unique=True, editable=False, default=new_case_id)
    title = models.CharField(max_length=TITLE_MAX_LENGTH)
    description = models.TextField(blank=True, default="", max_length=DESCRIPTION_MAX_LENGTH)
    project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.PROTECT, related_name="cases"
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assigned_cases",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_cases"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    # Bumped on every change (fields, tags, custom fields); used for
    # optimistic concurrency so two editors cannot silently overwrite.
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "athena_case"
        ordering = ["-updated_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="case_version_positive"
            ),
            models.CheckConstraint(condition=~models.Q(title=""), name="case_title_not_empty"),
        ]
        indexes = [
            # Dashboards: "my 10 most recent cases" and per-project lists.
            models.Index(fields=["-updated_at"], name="case_recent"),
            models.Index(fields=["assignee", "-updated_at"], name="case_assignee_recent"),
            models.Index(fields=["created_by", "-updated_at"], name="case_creator_recent"),
            models.Index(fields=["project", "-updated_at"], name="case_project_recent"),
            # Search-as-you-type: title prefix, then fragments anywhere. Django's
            # icontains/istartswith compile to UPPER(col) LIKE ..., so the
            # indexes are on UPPER(col) to be usable by those queries.
            models.Index(
                OpClass(Upper("title"), name="text_pattern_ops"), name="case_title_prefix"
            ),
            GinIndex(OpClass(Upper("title"), name="gin_trgm_ops"), name="case_title_trgm"),
            GinIndex(
                OpClass(Upper("description"), name="gin_trgm_ops"), name="case_description_trgm"
            ),
        ]

    def __str__(self) -> str:
        return self.public_id


class CaseTag(AbstractTagging):
    entity = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="taggings")

    class Meta:
        db_table = "athena_case_tag"
        constraints = AbstractTagging.tagging_constraints("case")
        indexes = AbstractTagging.tagging_indexes("case")


class CaseAttributeValue(TypedAttributeValue):
    entity = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="attribute_values")

    class Meta:
        db_table = "athena_case_attribute_value"
        constraints = TypedAttributeValue.value_constraints("case_attr")
        indexes = TypedAttributeValue.value_indexes("case_attr")


class CaseDeletionLog(models.Model):
    """One row per deleted case: which case, who deleted it, when.

    Separate from the case table (which loses the row) and append-only.
    The deleting user's name/email are PII and live encrypted on the user
    record; join through ``deleted_by`` to show them.
    """

    case_public_id = models.CharField(max_length=11, unique=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    deleted_by_public_id = models.CharField(max_length=11)
    deleted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "athena_case_deletion_log"
        ordering = ["-deleted_at", "-id"]
        indexes = [
            models.Index(fields=["-deleted_at"], name="case_deletion_recent"),
            models.Index(fields=["deleted_by", "-deleted_at"], name="case_deletion_by_user"),
        ]

    def __str__(self) -> str:
        return f"deleted {self.case_public_id}"
