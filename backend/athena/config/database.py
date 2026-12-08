"""Build Django's ``DATABASES`` entry for PostgreSQL from environment variables.

Connections are encrypted and mutually authenticated by default: the server
certificate is verified against ``POSTGRES_SSLROOTCERT`` including the host
name (``verify-full``), and the app presents a client certificate.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.core.exceptions import ImproperlyConfigured

from . import env as envlib

SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")
VERIFYING_SSL_MODES = ("verify-ca", "verify-full")


def ssl_options(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """libpq TLS options. Verifying modes require a CA file."""
    mode = envlib.get_choice("POSTGRES_SSLMODE", SSL_MODES, "verify-full", env=env)
    options = {"sslmode": mode}
    root_cert = envlib.get_str("POSTGRES_SSLROOTCERT", "", env=env)
    if mode in VERIFYING_SSL_MODES and not root_cert:
        raise ImproperlyConfigured(
            f"POSTGRES_SSLROOTCERT is required when POSTGRES_SSLMODE={mode}."
        )
    if root_cert:
        options["sslrootcert"] = root_cert
    cert = envlib.get_str("POSTGRES_SSLCERT", "", env=env)
    key = envlib.get_str("POSTGRES_SSLKEY", "", env=env)
    if bool(cert) != bool(key):
        raise ImproperlyConfigured("POSTGRES_SSLCERT and POSTGRES_SSLKEY must be set together.")
    if cert:
        options["sslcert"] = cert
        options["sslkey"] = key
    return options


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
            **ssl_options(env),
            "application_name": envlib.get_str("POSTGRES_APP_NAME", "athena_app", env=env),
            # Kill runaway queries server-side (milliseconds).
            "options": "-c statement_timeout={}".format(
                envlib.get_int("POSTGRES_STATEMENT_TIMEOUT_MS", 30000, minimum=0, env=env)
            ),
        },
    }
