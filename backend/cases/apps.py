from django.apps import AppConfig


class CasesConfig(AppConfig):
    name = "cases"
    verbose_name = "Athena cases"

    def ready(self) -> None:
        from tagging import rules

        from .review import enforce_review_order

        rules.register(enforce_review_order)
