"""Small, pure helpers for cleaning user-supplied text before storage.

Output escaping (HTML, JSON) is the job of the layer that renders data. These
helpers make sure what reaches PostgreSQL is well-formed: no NUL bytes (which
PostgreSQL rejects), no invisible control characters, bounded length.
"""

from __future__ import annotations

import re
import unicodedata

from .exceptions import ValidationFailed

_CONTROL_EXCEPT_NEWLINES = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CONTROL_ALL = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RUN = re.compile(r"\s+")

SEARCH_QUERY_MAX_LENGTH = 100


def clean_text(
    value: object,
    *,
    field: str,
    max_length: int,
    required: bool = False,
    multiline: bool = False,
) -> str:
    """Return ``value`` as safe, trimmed text or raise ``ValidationFailed``.

    Single-line text has every control character removed and whitespace runs
    collapsed. Multi-line text keeps newlines and tabs, normalising CRLF.
    """
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValidationFailed.for_field(field, "Must be text.")
    text = unicodedata.normalize("NFC", value)
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = _CONTROL_EXCEPT_NEWLINES.sub("", text).strip()
    else:
        text = _CONTROL_ALL.sub(" ", text)
        text = _WHITESPACE_RUN.sub(" ", text).strip()
    if required and not text:
        raise ValidationFailed.for_field(field, "This field is required.")
    if len(text) > max_length:
        raise ValidationFailed.for_field(field, f"Must be at most {max_length} characters.")
    return text


def normalize_search_query(value: object, *, max_length: int = SEARCH_QUERY_MAX_LENGTH) -> str:
    """Clean a search box value. Never raises: bad input becomes ``""``.

    Search-as-you-type sends a request per keystroke, so this is forgiving:
    non-strings and control characters are dropped and overlong input is cut.
    """
    if not isinstance(value, str):
        return ""
    text = _CONTROL_ALL.sub(" ", unicodedata.normalize("NFC", value))
    return _WHITESPACE_RUN.sub(" ", text).strip()[:max_length]
