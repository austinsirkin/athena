"""Pure conversion of user input into a custom field's typed value.

``coerce(definition, raw)`` returns the Python value to store or raises
``ValidationFailed`` naming the field. ``None`` (or ``""`` for non-text
types) means "clear this field".
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any

from django.utils import timezone

from core.exceptions import ValidationFailed
from core.text import clean_text

from .models import DataType

TEXT_MAX_LENGTH = 500
LONG_TEXT_MAX_LENGTH = 10000
NUMBER_MAX_ABS = Decimal("1e20")
NUMBER_PLACES = 10


def _fail(key: str, message: str) -> ValidationFailed:
    return ValidationFailed.for_field(key, message)


def coerce_text(key: str, raw: Any, *, multiline: bool = False) -> str | None:
    limit = LONG_TEXT_MAX_LENGTH if multiline else TEXT_MAX_LENGTH
    text = clean_text(raw, field=key, max_length=limit, multiline=multiline)
    return text or None


def coerce_number(key: str, raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool) or not isinstance(raw, int | float | str | Decimal):
        raise _fail(key, "Enter a number.")
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise _fail(key, "Enter a number.") from None
    if not value.is_finite() or abs(value) >= NUMBER_MAX_ABS:
        raise _fail(key, "Enter a finite number below 10^20.")
    quantized = value.quantize(Decimal(1).scaleb(-NUMBER_PLACES))
    if quantized != value:
        raise _fail(key, f"Use at most {NUMBER_PLACES} decimal places.")
    return value


def coerce_boolean(key: str, raw: Any) -> bool | None:
    if raw is None:
        return None
    if not isinstance(raw, bool):
        raise _fail(key, "Must be true or false.")
    return raw


def coerce_date(key: str, raw: Any) -> dt.date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, dt.datetime):
        raise _fail(key, "Enter a date without a time.")
    if isinstance(raw, dt.date):
        return raw
    if isinstance(raw, str):
        try:
            return dt.date.fromisoformat(raw.strip())
        except ValueError:
            pass
    raise _fail(key, "Enter a date as YYYY-MM-DD.")


def coerce_datetime(key: str, raw: Any) -> dt.datetime | None:
    if raw is None or raw == "":
        return None
    value = raw
    if isinstance(raw, str):
        try:
            value = dt.datetime.fromisoformat(raw.strip())
        except ValueError:
            raise _fail(key, "Enter a date and time in ISO 8601 format.") from None
    if not isinstance(value, dt.datetime):
        raise _fail(key, "Enter a date and time in ISO 8601 format.")
    if timezone.is_naive(value):
        raise _fail(key, "Include a time zone offset, e.g. 2026-01-31T09:00:00Z.")
    return value


def coerce_choice(key: str, raw: Any, choices: list[str]) -> str | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or raw not in choices:
        raise _fail(key, "Choose one of the listed options.")
    return raw


def coerce(definition, raw: Any) -> Any:
    key, kind = definition.key, definition.data_type
    if kind == DataType.TEXT:
        value = coerce_text(key, raw)
    elif kind == DataType.LONG_TEXT:
        value = coerce_text(key, raw, multiline=True)
    elif kind == DataType.NUMBER:
        value = coerce_number(key, raw)
    elif kind == DataType.BOOLEAN:
        value = coerce_boolean(key, raw)
    elif kind == DataType.DATE:
        value = coerce_date(key, raw)
    elif kind == DataType.DATETIME:
        value = coerce_datetime(key, raw)
    elif kind == DataType.CHOICE:
        value = coerce_choice(key, raw, list(definition.choices))
    else:  # pragma: no cover - guarded by a CHECK constraint
        raise _fail(key, "Unsupported field type.")
    if value is None and definition.is_required:
        raise _fail(key, "This field is required.")
    return value


def to_storable_json(kind: str, value: Any) -> Any:
    """Typed value -> JSON for encrypted storage (dates as ISO strings)."""
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def from_storable_json(kind: str, value: Any) -> Any:
    if value is None:
        return None
    if kind == DataType.NUMBER:
        return Decimal(value)
    if kind == DataType.DATE:
        return dt.date.fromisoformat(value)
    if kind == DataType.DATETIME:
        return dt.datetime.fromisoformat(value)
    return value
