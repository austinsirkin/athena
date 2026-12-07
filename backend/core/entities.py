"""The kinds of record that carry tags, custom attributes and audit history."""

from __future__ import annotations

from django.db import models


class EntityType(models.TextChoices):
    CASE = "case", "Case"
    USER = "user", "User"
    PROJECT = "project", "Project"
