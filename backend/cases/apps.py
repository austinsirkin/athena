"""Django app config: Cases, search, the review order, board moves and the project board."""

from django.apps import AppConfig


class CasesConfig(AppConfig):
    name = "cases"
    verbose_name = "Athena cases"

    def ready(self) -> None:
        # Imported here, not at the top: models must be loaded first. Registering
        # the review order with tagging's hook makes every step change obey it.
        from tagging import rules

        from .review import enforce_review_order, protect_completion

        rules.register(enforce_review_order)
        rules.register_order_rule(protect_completion)
