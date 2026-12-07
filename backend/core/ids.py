"""Public identifiers: short, random, uppercase alphanumeric, immutable.

Every user-facing record (case, user, project, tag, ...) gets a ``public_id``
like ``C7K2M9QX4PA``: a one-letter type prefix followed by ten characters of
Crockford base32 (no I, L, O or U, so ids read aloud unambiguously). Ten
characters carry 50 bits of randomness from :mod:`secrets`, so ids cannot be
guessed or enumerated, and they reveal nothing about record counts.

Internal integer primary keys stay private to the database; only public ids
leave the service layer. The database refuses any change to a public id
(see ``core/sql.py``).
"""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RANDOM_LENGTH = 10
PUBLIC_ID_LENGTH = RANDOM_LENGTH + 1
PREFIXES = {
    "case": "C",
    "user": "U",
    "project": "P",
    "tag": "T",
    "tag_category": "G",
    "attribute": "A",
}
_PATTERN = re.compile(rf"^[A-Z][{ALPHABET}]{{{RANDOM_LENGTH}}}$")


def generate_public_id(kind: str) -> str:
    """Return a new random public id for a record of ``kind``."""
    try:
        prefix = PREFIXES[kind]
    except KeyError:
        raise ValueError(f"unknown public id kind: {kind!r}") from None
    return prefix + "".join(secrets.choice(ALPHABET) for _ in range(RANDOM_LENGTH))


def is_valid_public_id(value: object, kind: str | None = None) -> bool:
    """True if ``value`` is a well-formed public id (of ``kind``, if given)."""
    if not isinstance(value, str) or not _PATTERN.fullmatch(value):
        return False
    return kind is None or value[0] == PREFIXES.get(kind)


def normalize_public_id(value: object) -> str | None:
    """Uppercase and trim user input; return None if it cannot be an id."""
    if not isinstance(value, str):
        return None
    candidate = value.strip().upper()
    return candidate if is_valid_public_id(candidate) else None


# Model-field defaults. Migrations reference these by import path, so they
# must be plain module-level functions with stable names.
def new_case_id() -> str:
    return generate_public_id("case")


def new_user_id() -> str:
    return generate_public_id("user")


def new_project_id() -> str:
    return generate_public_id("project")


def new_tag_id() -> str:
    return generate_public_id("tag")


def new_tag_category_id() -> str:
    return generate_public_id("tag_category")


def new_attribute_id() -> str:
    return generate_public_id("attribute")
