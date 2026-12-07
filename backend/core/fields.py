"""Model fields that encrypt their values with :mod:`core.crypto`."""

from __future__ import annotations

import json
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from . import crypto


class EncryptedTextField(models.TextField):
    """Stores ``str`` values as Fernet tokens. Not filterable or sortable in SQL:
    pair it with a blind index when it must be searched."""

    description = "Encrypted text"

    def get_prep_value(self, value: Any) -> Any:
        value = super().get_prep_value(value)
        if value is None:
            return None
        return crypto.encrypt_str(str(value))

    def from_db_value(self, value: Any, expression: Any, connection: Any) -> Any:
        if value is None:
            return None
        return crypto.decrypt_str(value)

    def get_lookup(self, lookup_name: str):
        if lookup_name != "isnull":
            return None  # equality on ciphertext is meaningless; fail loudly
        return super().get_lookup(lookup_name)


class EncryptedBinaryField(models.TextField):
    """Stores ``bytes`` (e.g. an avatar image) as a Fernet token."""

    description = "Encrypted binary data"

    def get_prep_value(self, value: Any) -> Any:
        if value is None:
            return None
        return crypto.encrypt_bytes(bytes(value))

    def from_db_value(self, value: Any, expression: Any, connection: Any) -> Any:
        if value is None:
            return None
        return crypto.decrypt_bytes(value)

    def to_python(self, value: Any) -> Any:
        return value

    def get_lookup(self, lookup_name: str):
        return super().get_lookup(lookup_name) if lookup_name == "isnull" else None


class EncryptedJSONField(models.TextField):
    """Stores any JSON-serialisable value, encrypted."""

    description = "Encrypted JSON"

    def get_prep_value(self, value: Any) -> Any:
        if value is None:
            return None
        return crypto.encrypt_str(json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True))

    def from_db_value(self, value: Any, expression: Any, connection: Any) -> Any:
        if value is None:
            return None
        return json.loads(crypto.decrypt_str(value))

    def to_python(self, value: Any) -> Any:
        return value

    def get_lookup(self, lookup_name: str):
        return super().get_lookup(lookup_name) if lookup_name == "isnull" else None
