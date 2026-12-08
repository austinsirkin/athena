"""Django app config: Projects, membership and each project's required review workflow."""

from django.apps import AppConfig


class ProjectsConfig(AppConfig):
    name = "projects"
    verbose_name = "Athena projects"

    def ready(self) -> None:
        # Imported here, not at the top: models must be loaded first. The first
        # Admin finds a review workflow ready, so a project can be made at once.
        from accounts.services.registration import on_first_admin

        from .starter import prepare_installation

        on_first_admin(prepare_installation)
