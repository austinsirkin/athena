"""WSGI entry point (Gunicorn serves ``athena.wsgi:application``)."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "athena.settings.production")
application = get_wsgi_application()
