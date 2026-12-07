"""Build Django's ``DATABASES`` entry for PostgreSQL from environment variables."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from . import env as envlib

SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")


def postgres_config(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return the ``default`` database settings.

    Required: ``POSTGRES_HOST``, ``POSTGRES_DB``, ``POSTGRES_USER``,
    ``POSTGRES_PASSWORD``. Everything else has a safe default.
    """
    return {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": envlib.get_str("POSTGRES_HOST", env=env),
        "PORT": envlib.get_int("POSTGRES_PORT", 5432, minimum=1, maximum=65535, env=env),
        "NAME": envlib.get_str("POSTGRES_DB", env=env),
        "USER": envlib.get_str("POSTGRES_USER", env=env),
        "PASSWORD": envlib.get_str("POSTGRES_PASSWORD", env=env),
        # Persistent connections; 0 closes after each request.
        "CONN_MAX_AGE": envlib.get_int("POSTGRES_CONN_MAX_AGE", 60, minimum=0, env=env),
        "CONN_HEALTH_CHECKS": True,
        "ATOMIC_REQUESTS": False,
        "OPTIONS": {
            "connect_timeout": envlib.get_int(
                "POSTGRES_CONNECT_TIMEOUT", 5, minimum=1, maximum=60, env=env
            ),
            "sslmode": envlib.get_choice("POSTGRES_SSLMODE", SSL_MODES, "prefer", env=env),
            "application_name": envlib.get_str("POSTGRES_APP_NAME", "athena_app", env=env),
            # Kill runaway queries server-side (milliseconds).
            "options": "-c statement_timeout={}".format(
                envlib.get_int("POSTGRES_STATEMENT_TIMEOUT_MS", 30000, minimum=0, env=env)
            ),
        },
    }
