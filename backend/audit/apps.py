"""Django app config: The append-only change history every module writes to."""

from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "audit"
    verbose_name = "Athena audit"
