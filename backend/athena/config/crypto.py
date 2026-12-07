"""Validation for application encryption keys (format only, no crypto deps).

* ``ATHENA_FIELD_ENCRYPTION_KEYS``: comma-separated Fernet keys, newest
  first. The first encrypts; all decrypt, which allows rotation.
* ``ATHENA_SEARCH_HMAC_KEY``: keys blind indexes over encrypted fields. It is
  independent of the Fernet keys; rotating it requires a reindex.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping

from django.core.exceptions import ImproperlyConfigured

from . import env as envlib

FERNET_KEY_BYTES = 32
MIN_HMAC_KEY_BYTES = 32


def decode_urlsafe_b64(value: str) -> bytes:
    """Decode URL-safe base64, tolerating missing padding; raise ValueError."""
    padded = value + "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise ValueError("not URL-safe base64") from exc


def validate_fernet_key(key: str) -> str:
    """Return ``key`` if it is a 32-byte URL-safe base64 Fernet key."""
    if len(key) != 44 or not key.endswith("="):
        raise ValueError("Fernet keys are 44 characters of padded URL-safe base64")
    if "+" in key or "/" in key:
        raise ValueError("Fernet keys use URL-safe base64 ('-' and '_')")
    if len(decode_urlsafe_b64(key)) != FERNET_KEY_BYTES:
        raise ValueError("Fernet keys decode to exactly 32 bytes")
    return key


def field_encryption_keys(env: Mapping[str, str] | None = None) -> list[str]:
    name = "ATHENA_FIELD_ENCRYPTION_KEYS"
    keys = envlib.get_list(name, env=env)
    if not keys:
        raise ImproperlyConfigured(f"Required environment variable {name} is not set.")
    if len(set(keys)) != len(keys):
        raise ImproperlyConfigured(f"{name} contains a duplicate key.")
    for position, key in enumerate(keys, start=1):
        try:
            validate_fernet_key(key)
        except ValueError as exc:
            # Never echo key material.
            raise ImproperlyConfigured(f"{name}: key #{position} is invalid ({exc}).") from None
    return keys


def search_hmac_key(env: Mapping[str, str] | None = None) -> str:
    name = "ATHENA_SEARCH_HMAC_KEY"
    key = envlib.get_str(name, env=env)
    try:
        raw = decode_urlsafe_b64(key)
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be URL-safe base64.") from None
    if len(raw) < MIN_HMAC_KEY_BYTES:
        raise ImproperlyConfigured(f"{name} must decode to at least {MIN_HMAC_KEY_BYTES} bytes.")
    return key
