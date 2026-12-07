"""Production settings: everything comes from the environment.

Refuses to start with DEBUG on, or with a database connection that is not
encrypted and verified (sslmode=verify-full).
"""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import DATABASES, DEBUG

if DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be false with production settings.")

if DATABASES["default"]["OPTIONS"].get("sslmode") != "verify-full":
    raise ImproperlyConfigured("POSTGRES_SSLMODE must be verify-full with production settings.")
