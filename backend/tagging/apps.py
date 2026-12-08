"""Django app config: Tags, tag categories (review workflows) and the step-change rule hook
(``tagging.rules``).
"""

from django.apps import AppConfig


class TaggingConfig(AppConfig):
    name = "tagging"
    verbose_name = "Athena tagging"
