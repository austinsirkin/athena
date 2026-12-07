"""Test settings: Postgres (same engine as production), fast hashing."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-insecure-key")
os.environ.setdefault("POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("POSTGRES_DB", "athena_db")
os.environ.setdefault("POSTGRES_USER", "athena_app")
os.environ.setdefault("POSTGRES_PASSWORD", "athena_test_password")
# Fixed, test-only keys (never used outside tests).
os.environ.setdefault(
    "ATHENA_FIELD_ENCRYPTION_KEYS", "dGVzdC1vbmx5LWZpZWxkLWtleS0wMDAwMDAwMDAwMDA="
)
os.environ.setdefault("ATHENA_SEARCH_HMAC_KEY", "dGVzdC1vbmx5LXNlYXJjaC1obWFjLWtleS0wMDAwMDAw")

from .base import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": []}  # noqa: F405
