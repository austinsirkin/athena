"""Field-level encryption and blind indexes for PII.

Encryption
    PII columns (user email, name, bio, notes, avatar, user custom fields,
    audit payloads) are stored as Fernet tokens (AES-128-CBC + HMAC-SHA256,
    random IV, authenticated) using ``MultiFernet`` over
    ``ATHENA_FIELD_ENCRYPTION_KEYS``: the first key encrypts, every key
    decrypts. Rotation: prepend a new key, run ``manage.py reencrypt_pii``,
    then drop the old key.

Blind indexes
    Encrypted values cannot be searched by PostgreSQL, so searchable PII also
    gets keyed HMAC-SHA256 digests under ``ATHENA_SEARCH_HMAC_KEY`` (a separate
    key; rotating it requires ``manage.py rebuild_blind_indexes``):

    * ``blind_index``: full digest of a normalised value, for exact lookups
      and uniqueness (login by email).
    * ``search_tokens``: 32-bit digests of every trigram plus 1-2 character
      word prefixes, stored in an indexed integer array. A query's tokens
      must all be present; candidates are then decrypted and checked, so
      results are exact. The database sees only which rows share tokens,
      never the text: the leak is token frequency, the documented trade-off
      for search-as-you-type on encrypted data.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import unicodedata
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

ENCRYPTION_KEYS_SETTING = "ATHENA_FIELD_ENCRYPTION_KEYS"
HMAC_KEY_SETTING = "ATHENA_SEARCH_HMAC_KEY"
MIN_HMAC_KEY_BYTES = 32
TRIGRAM = 3


class DecryptionError(Exception):
    """A stored value could not be decrypted (wrong key or tampered data)."""


# --- Key loading --------------------------------------------------------------


def _setting(name: str) -> object:
    # Loaded and format-checked at startup by athena.config.crypto; parsed
    # again here so a bad override (tests, shell) still fails closed.
    return getattr(settings, name, None)


def parse_encryption_keys(raw: object) -> list[str]:
    """Accept a list or a comma-separated string of Fernet keys; validate each."""
    items = raw if isinstance(raw, list | tuple) else str(raw or "").split(",")
    keys = [str(k).strip() for k in items if str(k).strip()]
    if not keys:
        raise ImproperlyConfigured(f"{ENCRYPTION_KEYS_SETTING} must contain at least one key.")
    for index, key in enumerate(keys):
        try:
            Fernet(key)
        except ValueError, binascii.Error:
            raise ImproperlyConfigured(
                f"{ENCRYPTION_KEYS_SETTING} key #{index + 1} is not a valid Fernet key "
                "(32 bytes, URL-safe base64)."
            ) from None
    return keys


def parse_hmac_key(raw: object) -> bytes:
    """Decode the URL-safe base64 HMAC key; require at least 32 bytes."""
    text = str(raw or "").strip()
    try:
        key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError, binascii.Error:
        key = b""
    if len(key) < MIN_HMAC_KEY_BYTES:
        raise ImproperlyConfigured(
            f"{HMAC_KEY_SETTING} must be URL-safe base64 of at least {MIN_HMAC_KEY_BYTES} bytes."
        )
    return key


@lru_cache(maxsize=1)
def _fernet() -> MultiFernet:
    return MultiFernet(
        [Fernet(k) for k in parse_encryption_keys(_setting(ENCRYPTION_KEYS_SETTING))]
    )


@lru_cache(maxsize=1)
def _hmac_key() -> bytes:
    return parse_hmac_key(_setting(HMAC_KEY_SETTING))


def reset_key_cache() -> None:
    """Forget loaded keys (tests and key rotation commands)."""
    _fernet.cache_clear()
    _hmac_key.cache_clear()


# --- Encryption -----------------------------------------------------------------


def encrypt_bytes(data: bytes) -> str:
    if not isinstance(data, bytes | bytearray | memoryview):
        raise TypeError("encrypt_bytes expects bytes")
    return _fernet().encrypt(bytes(data)).decode("ascii")


def decrypt_bytes(token: str) -> bytes:
    try:
        return _fernet().decrypt(token.encode("ascii"))
    except InvalidToken, UnicodeEncodeError, AttributeError:
        raise DecryptionError("stored value could not be decrypted") from None


def encrypt_str(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("encrypt_str expects str")
    return encrypt_bytes(value.encode("utf-8"))


def decrypt_str(token: str) -> str:
    return decrypt_bytes(token).decode("utf-8")


def rotate_token(token: str) -> str:
    """Re-encrypt ``token`` under the current first key."""
    try:
        return _fernet().rotate(token.encode("ascii")).decode("ascii")
    except InvalidToken, UnicodeEncodeError, AttributeError:
        raise DecryptionError("stored value could not be decrypted") from None


# --- Blind indexes -----------------------------------------------------------------


def normalize_for_index(value: str) -> str:
    """Case- and width-insensitive form used for every blind index."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _digest(context: str, value: str) -> bytes:
    message = f"{context}\x1f{value}".encode()
    return hmac.new(_hmac_key(), message, hashlib.sha256).digest()


def blind_index(value: str, *, context: str) -> str:
    """Hex HMAC of the normalised value; equal inputs give equal outputs."""
    return _digest(context, normalize_for_index(value)).hex()


def _token(context: str, gram: str) -> int:
    return int.from_bytes(_digest(context, gram)[:4], "big", signed=True)


def _grams_for_text(text: str) -> set[str]:
    grams: set[str] = set()
    for word in text.split(" "):
        grams.update(f"p:{word[:n]}" for n in (1, 2) if len(word) >= n)
    grams.update(f"t:{text[i : i + TRIGRAM]}" for i in range(len(text) - TRIGRAM + 1))
    return grams


def _grams_for_query(query: str) -> set[str]:
    if len(query) >= TRIGRAM:
        return {f"t:{query[i : i + TRIGRAM]}" for i in range(len(query) - TRIGRAM + 1)}
    if query and " " not in query:
        return {f"p:{query}"}
    return set()


def search_tokens(*values: str, context: str) -> list[int]:
    """Tokens to store for ``values`` (sorted, de-duplicated)."""
    grams: set[str] = set()
    for value in values:
        if value:
            grams |= _grams_for_text(normalize_for_index(value))
    return sorted({_token(context, g) for g in grams})


def query_tokens(query: str, *, context: str) -> list[int]:
    """Tokens a stored row must contain to possibly match ``query``.

    Empty when the query is too short to search (callers return no results).
    """
    return sorted({_token(context, g) for g in _grams_for_query(normalize_for_index(query))})


def matches(query: str, *values: str) -> bool:
    """Exact post-filter after a token match: normalised substring test."""
    needle = normalize_for_index(query)
    return bool(needle) and any(needle in normalize_for_index(v or "") for v in values)
