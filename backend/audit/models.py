"""Append-only history of every change to cases, users and projects.

One row per change: who (actor), when, what kind of change, the entity's
version after the change, and a field-level diff. The diff can contain PII
(user changes) so it is always stored encrypted. A database trigger makes
the table append-only.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.entities import EntityType
from core.fields import EncryptedJSONField


class Action(models.TextChoices):
    CREATED = "created", "Created"
    UPDATED = "updated", "Updated"
    DELETED = "deleted", "Deleted"
    TAGGED = "tagged", "Tag added"
    UNTAGGED = "untagged", "Tag removed"
    ATTRIBUTE_SET = "attribute_set", "Field set"
    ATTRIBUTE_CLEARED = "attribute_cleared", "Field cleared"
    ROLE_CHANGED = "role_changed", "Role changed"
    MEMBER_ADDED = "member_added", "Member added"
    MEMBER_REMOVED = "member_removed", "Member removed"
    AVATAR_CHANGED = "avatar_changed", "Icon changed"
    DEACTIVATED = "deactivated", "Deactivated"
    REACTIVATED = "reactivated", "Reactivated"


class AuditEvent(models.Model):
    entity_type = models.CharField(max_length=10, choices=EntityType.choices)
    entity_public_id = models.CharField(max_length=11)
    entity_version = models.PositiveIntegerField(null=True, blank=True)
    action = models.CharField(max_length=20, choices=Action.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    actor_public_id = models.CharField(max_length=11)
    occurred_at = models.DateTimeField(auto_now_add=True)
    changes = EncryptedJSONField(default=dict)

    class Meta:
        db_table = "athena_audit_event"
        ordering = ["-occurred_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(entity_type__in=EntityType.values), name="audit_entity_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(action__in=Action.values), name="audit_action_valid"
            ),
        ]
        indexes = [
            models.Index(
                fields=["entity_type", "entity_public_id", "-occurred_at"],
                name="audit_entity_history",
            ),
            models.Index(fields=["actor", "-occurred_at"], name="audit_actor_recent"),
        ]

    def __str__(self) -> str:
        return f"{self.entity_type}:{self.entity_public_id} {self.action}"
