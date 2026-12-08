"""ASGI entry point (not used by the deployment; kept for Django tooling)."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "athena.settings.production")
application = get_asgi_application()
