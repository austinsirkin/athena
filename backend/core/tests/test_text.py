import pytest

from core.exceptions import ValidationFailed
from core.text import clean_text, normalize_search_query


def test_single_line_collapses_whitespace_and_strips_controls():
    assert clean_text("  a\tb\n\x00c\x07  ", field="f", max_length=50) == "a b c"


def test_multiline_keeps_newlines_normalises_crlf_and_drops_nul():
    assert clean_text("a\r\nb\rc\x00\x1b", field="f", max_length=50, multiline=True) == "a\nb\nc"


def test_none_becomes_empty_when_optional():
    assert clean_text(None, field="f", max_length=5) == ""


def test_required_rejects_blank():
    with pytest.raises(ValidationFailed) as exc:
        clean_text("   \x00 ", field="title", max_length=5, required=True)
    assert exc.value.field_errors == {"title": ["This field is required."]}


def test_too_long_is_rejected_after_cleaning():
    assert clean_text("ab   ", field="f", max_length=2) == "ab"
    with pytest.raises(ValidationFailed):
        clean_text("abc", field="f", max_length=2)


@pytest.mark.parametrize("value", [1, 1.5, b"bytes", ["x"], {"a": 1}])
def test_non_text_is_rejected(value):
    with pytest.raises(ValidationFailed, match="Must be text"):
        clean_text(value, field="f", max_length=10)


def test_unicode_is_nfc_normalised():
    assert clean_text("é", field="f", max_length=5) == "é"


def test_html_is_stored_verbatim_for_the_renderer_to_escape():
    assert clean_text("<script>x</script>", field="f", max_length=50) == "<script>x</script>"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("  hello   world ", "hello world"),
        ("\x00drop\x1f", "drop"),
        (None, ""),
        (42, ""),
        ("x" * 500, "x" * 100),
    ],
)
def test_search_query_normalisation_never_raises(raw, expected):
    assert normalize_search_query(raw) == expected
