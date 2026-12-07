"""Test settings: Postgres (same engine as production), fast hashing."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-insecure-key")
os.environ.setdefault("POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("POSTGRES_DB", "athena_db")
os.environ.setdefault("POSTGRES_USER", "athena_app")
os.environ.setdefault("POSTGRES_PASSWORD", "athena_test_password")
# TLS to the test database is verified like production. scripts/test-backend.sh
# mounts certificates at /etc/athena/tls; override for other setups.
os.environ.setdefault("POSTGRES_SSLMODE", "verify-full")
os.environ.setdefault("POSTGRES_SSLROOTCERT", "/etc/athena/tls/ca.crt")
os.environ.setdefault("POSTGRES_SSLCERT", "/etc/athena/tls/db-client.crt")
os.environ.setdefault("POSTGRES_SSLKEY", "/etc/athena/tls/db-client.key")
# Deterministic, test-only keys (never used outside the test suite).
os.environ.setdefault(
    "ATHENA_FIELD_ENCRYPTION_KEYS",
    "dGVzdC1vbmx5LWZpZWxkLWtleS0wMS0zMi1ieXRlcyE=,dGVzdC1vbmx5LWZpZWxkLWtleS0wMi0zMi1ieXRlcyE=",
)
os.environ.setdefault("ATHENA_SEARCH_HMAC_KEY", "dGVzdC1vbmx5LXNlYXJjaC1obWFjLWtleS0zMi1ieXRlcyE")

from .base import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
# Global per-IP/per-user throttles off for speed; the login/signup scoped
# throttles stay on (tests clear the cache between tests).
REST_FRAMEWORK = {  # noqa: F405
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_THROTTLE_CLASSES": [],
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
