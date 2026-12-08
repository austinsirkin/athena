"""Django app config: Shared plumbing (ids, errors, crypto, text cleaning, the entity registry).
Depends on no other module.
"""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Athena core"
