"""Typed accessors for environment variables.

Each helper does one thing, takes the environment mapping as an optional
argument (so it is trivially unit-testable and portable to serverless
handlers), and raises ``ImproperlyConfigured`` with a clear message instead
of failing deep inside Django when a value is missing or malformed.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from django.core.exceptions import ImproperlyConfigured

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})
_MISSING = object()


def _source(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def get_str(name: str, default: object = _MISSING, env: Mapping[str, str] | None = None) -> str:
    """Return a non-empty string, or ``default``; raise if required and absent."""
    raw = _source(env).get(name)
    if raw is None or raw.strip() == "":
        if default is _MISSING:
            raise ImproperlyConfigured(f"Required environment variable {name} is not set.")
        return default  # type: ignore[return-value]
    return raw.strip()


def get_bool(name: str, default: bool = False, env: Mapping[str, str] | None = None) -> bool:
    """Parse common truthy/falsy spellings; reject anything ambiguous."""
    raw = _source(env).get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ImproperlyConfigured(f"Environment variable {name} must be a boolean, got {raw!r}.")


def get_int(
    name: str,
    default: int | None = None,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Parse an integer and enforce optional inclusive bounds."""
    raw = _source(env).get(name)
    if raw is None or raw.strip() == "":
        if default is None:
            raise ImproperlyConfigured(f"Required environment variable {name} is not set.")
        value = default
    else:
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise ImproperlyConfigured(
                f"Environment variable {name} must be an integer, got {raw!r}."
            ) from exc
    if minimum is not None and value < minimum:
        raise ImproperlyConfigured(f"Environment variable {name} must be >= {minimum}.")
    if maximum is not None and value > maximum:
        raise ImproperlyConfigured(f"Environment variable {name} must be <= {maximum}.")
    return value


def get_list(
    name: str, default: list[str] | None = None, env: Mapping[str, str] | None = None
) -> list[str]:
    """Split a comma-separated value, dropping blanks and surrounding spaces."""
    raw = _source(env).get(name)
    if raw is None or raw.strip() == "":
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


def get_choice(
    name: str,
    choices: tuple[str, ...],
    default: str,
    env: Mapping[str, str] | None = None,
) -> str:
    """Return a value restricted to ``choices`` (case-insensitive)."""
    if default not in choices:
        raise ValueError(f"default {default!r} is not one of {choices!r}")
    value = get_str(name, default, env=env).lower()
    if value not in choices:
        raise ImproperlyConfigured(
            f"Environment variable {name} must be one of {', '.join(choices)}, got {value!r}."
        )
    return value
