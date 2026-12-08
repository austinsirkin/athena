"""Projects group cases and users. Project data is not PII: plaintext."""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models
from django.db.models.functions import Lower, Upper

from attributes.models import TypedAttributeValue
from core.ids import new_project_id
from tagging.models import AbstractTagging


class Project(models.Model):
    public_id = models.CharField(max_length=11, unique=True, editable=False, default=new_project_id)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="", max_length=20000)
    is_archived = models.BooleanField(default=False)
    # The review workflow whose steps are this project's board columns: an
    # exclusive tag category that applies to cases. Required; PROTECT keeps a
    # workflow from disappearing under a project.
    workflow = models.ForeignKey(
        "tagging.TagCategory", on_delete=models.PROTECT, related_name="projects"
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="ProjectMembership",
        through_fields=("project", "user"),
        related_name="projects",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "athena_project"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="project_name_ci_unique"),
        ]
        indexes = [
            models.Index(
                OpClass(Upper("name"), name="text_pattern_ops"), name="project_name_prefix"
            ),
            GinIndex(OpClass(Upper("name"), name="gin_trgm_ops"), name="project_name_trgm"),
            models.Index(fields=["is_archived", "name"], name="project_active_name"),
        ]

    def __str__(self) -> str:
        return str(self.name)


class ProjectMembership(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_memberships"
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "athena_project_membership"
        constraints = [
            models.UniqueConstraint("project", "user", name="project_member_once"),
        ]
        indexes = [models.Index(fields=["user", "project"], name="membership_user_project")]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.project_id}"


class ProjectTag(AbstractTagging):
    entity = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="taggings")

    class Meta:
        db_table = "athena_project_tag"
        constraints = AbstractTagging.tagging_constraints("project")
        indexes = AbstractTagging.tagging_indexes("project")


class ProjectAttributeValue(TypedAttributeValue):
    entity = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="attribute_values")

    class Meta:
        db_table = "athena_project_attribute_value"
        constraints = TypedAttributeValue.value_constraints("project_attr")
        indexes = TypedAttributeValue.value_indexes("project_attr")
