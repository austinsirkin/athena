"""Production settings: everything comes from the environment."""

from .base import *  # noqa: F403
from .base import DEBUG

if DEBUG:  # pragma: no cover - exercised in a subprocess test
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("DJANGO_DEBUG must be false with production settings.")
