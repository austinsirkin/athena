"""Local development settings."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "dev-only-insecure-key-do-not-use-in-production")
os.environ.setdefault("DJANGO_DEBUG", "true")
# Development-only keys (never use outside a laptop).
os.environ.setdefault(
    "ATHENA_FIELD_ENCRYPTION_KEYS", "ZGV2LW9ubHktZmllbGQta2V5LTMyLWJ5dGVzLTAwMDA="
)
os.environ.setdefault("ATHENA_SEARCH_HMAC_KEY", "ZGV2LW9ubHktc2VhcmNoLWhtYWMta2V5LTMyLWJ5dGVz")
os.environ.setdefault("DJANGO_SECURE_COOKIES", "false")
os.environ.setdefault("DJANGO_HSTS_SECONDS", "0")

from .base import *  # noqa: E402,F403
