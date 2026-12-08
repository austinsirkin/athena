import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest

from attributes import coercion
from attributes.models import DataType
from core.exceptions import ValidationFailed


def definition(data_type, *, required=False, choices=()):
    return SimpleNamespace(
        key="field", data_type=data_type, is_required=required, choices=list(choices)
    )


@pytest.mark.parametrize(
    "data_type,raw,expected",
    [
        (DataType.TEXT, "  hello\nworld ", "hello world"),
        (DataType.TEXT, "", None),
        (DataType.LONG_TEXT, "a\r\nb", "a\nb"),
        (DataType.NUMBER, 3, Decimal(3)),
        (DataType.NUMBER, "2.50", Decimal("2.50")),
        (DataType.NUMBER, 1.5, Decimal("1.5")),
        (DataType.NUMBER, "-0.0000000001", Decimal("-0.0000000001")),
        (DataType.NUMBER, "", None),
        (DataType.BOOLEAN, True, True),
        (DataType.BOOLEAN, False, False),
        (DataType.BOOLEAN, None, None),
        (DataType.DATE, "2026-01-31", dt.date(2026, 1, 31)),
        (DataType.DATE, dt.date(2026, 1, 31), dt.date(2026, 1, 31)),
        (DataType.DATETIME, "2026-01-31T09:00:00Z", dt.datetime(2026, 1, 31, 9, tzinfo=dt.UTC)),
        (DataType.CHOICE, "High", "High"),
        (DataType.CHOICE, None, None),
    ],
)
def test_valid_values(data_type, raw, expected):
    assert coercion.coerce(definition(data_type, choices=["Low", "High"]), raw) == expected


@pytest.mark.parametrize(
    "data_type,raw",
    [
        (DataType.TEXT, 5),
        (DataType.TEXT, "x" * 501),
        (DataType.LONG_TEXT, "x" * 10001),
        (DataType.NUMBER, "abc"),
        (DataType.NUMBER, True),
        (DataType.NUMBER, "NaN"),
        (DataType.NUMBER, "Infinity"),
        (DataType.NUMBER, "1e20"),
        (DataType.NUMBER, "0.00000000001"),
        (DataType.NUMBER, [1]),
        (DataType.BOOLEAN, "true"),
        (DataType.BOOLEAN, 1),
        (DataType.DATE, "31/01/2026"),
        (DataType.DATE, dt.datetime(2026, 1, 1, tzinfo=dt.UTC)),
        (DataType.DATE, 20260131),
        (DataType.DATETIME, "2026-01-31T09:00:00"),  # naive
        (DataType.DATETIME, dt.datetime(2026, 1, 31)),
        (DataType.DATETIME, "yesterday"),
        (DataType.DATETIME, 5),
        (DataType.CHOICE, "Medium"),
        (DataType.CHOICE, "high"),
        (DataType.CHOICE, 1),
    ],
)
def test_invalid_values_name_the_field(data_type, raw):
    with pytest.raises(ValidationFailed) as exc:
        coercion.coerce(definition(data_type, choices=["Low", "High"]), raw)
    assert "field" in exc.value.field_errors


@pytest.mark.parametrize("data_type", list(DataType))
def test_required_fields_cannot_be_cleared(data_type):
    with pytest.raises(ValidationFailed, match="required"):
        coercion.coerce(definition(data_type, required=True, choices=["a"]), None)


@pytest.mark.parametrize(
    "data_type,value",
    [
        (DataType.NUMBER, Decimal("1.25")),
        (DataType.DATE, dt.date(2026, 1, 2)),
        (DataType.DATETIME, dt.datetime(2026, 1, 2, 3, 4, tzinfo=dt.UTC)),
        (DataType.TEXT, "x"),
        (DataType.BOOLEAN, False),
        (DataType.CHOICE, None),
    ],
)
def test_json_storage_round_trip(data_type, value):
    stored = coercion.to_storable_json(data_type, value)
    assert coercion.from_storable_json(data_type, stored) == value
