"""Domain errors raised by service functions.

Services never return HTTP responses. They raise one of these, each with a
stable machine-readable ``code`` that the API layer maps to a status code
(``NotFound`` -> 404, ``PermissionDenied`` -> 403, ``ValidationFailed`` -> 400,
``Conflict`` -> 409). Messages are safe to show to end users: they never
contain SQL, stack traces or other users' private data.
"""

from __future__ import annotations

from collections.abc import Mapping


class AthenaError(Exception):
    """Base class for every expected, user-facing domain failure."""

    code = "error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message or self.__class__.__doc__ or self.code)
        self.message = message or (self.__class__.__doc__ or self.code).strip()
        if code is not None:
            self.code = code


class NotFound(AthenaError):
    """The requested record does not exist."""

    code = "not_found"


class PermissionDenied(AthenaError):
    """You do not have permission to do that."""

    code = "permission_denied"


class Conflict(AthenaError):
    """The record changed or already exists; reload and try again."""

    code = "conflict"


class ValidationFailed(AthenaError):
    """The submitted data is invalid."""

    code = "invalid"

    def __init__(
        self,
        message: str = "",
        *,
        field_errors: Mapping[str, list[str] | str] | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.field_errors: dict[str, list[str]] = {
            key: [value] if isinstance(value, str) else list(value)
            for key, value in (field_errors or {}).items()
        }

    @classmethod
    def for_field(cls, field: str, message: str, *, code: str | None = None) -> ValidationFailed:
        return cls(message, field_errors={field: [message]}, code=code)
