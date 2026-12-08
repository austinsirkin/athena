"""Django app config: Admin-defined custom fields (EAV) for cases, users and projects."""

from django.apps import AppConfig


class AttributesConfig(AppConfig):
    name = "attributes"
    verbose_name = "Athena attributes"
