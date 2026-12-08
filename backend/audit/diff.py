"""Pure helpers for building audit payloads."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal
from typing import Any


def to_jsonable(value: Any) -> Any:
    """Make a value safe for JSON without losing meaning."""
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_jsonable(v) for v in value]
    return value


def diff_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, dict]:
    """``{"field": {"from": old, "to": new}}`` for every key whose value changed."""
    changes = {}
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old != new:
            changes[key] = {"from": to_jsonable(old), "to": to_jsonable(new)}
    return changes
