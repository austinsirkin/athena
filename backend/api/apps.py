"""Django app config: The HTTP layer: DRF views, serializers and presenters over the service
functions. The only module that uses DRF.
"""

from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = "api"
    verbose_name = "Athena REST API"

    def ready(self) -> None:
        from . import schema  # noqa: F401  (registers OpenAPI extensions)
