"""The shared error shape, unit by unit and end to end."""

from __future__ import annotations

import logging
from unittest import mock

import pytest
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf

from api import errors
from core.exceptions import AthenaError, Conflict, NotFound, PermissionDenied, ValidationFailed

from .conftest import API


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (ValidationFailed.for_field("title", "Required."), 400, "invalid"),
        (PermissionDenied(), 403, "permission_denied"),
        (NotFound(), 404, "not_found"),
        (Conflict("dup", code="duplicate"), 409, "duplicate"),
        (AthenaError("odd"), 400, "error"),
    ],
)
def test_domain_errors_map_to_status(exc, status, code):
    response = errors.exception_handler(exc, {})
    assert response.status_code == status
    assert response.data["code"] == code
    assert response.data["message"]


def test_field_errors_are_lists_of_strings():
    response = errors.exception_handler(
        ValidationFailed("bad", field_errors={"a": "one", "b": ["x", "y"]}), {}
    )
    assert response.data["field_errors"] == {"a": ["one"], "b": ["x", "y"]}


def test_field_errors_omitted_when_empty():
    assert "field_errors" not in errors.exception_handler(NotFound(), {}).data


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (drf.NotAuthenticated(), 401, "not_authenticated"),
        (drf.PermissionDenied(), 403, "permission_denied"),
        (drf.MethodNotAllowed("PUT"), 405, "method_not_allowed"),
        (drf.UnsupportedMediaType("text/plain"), 415, "unsupported_media_type"),
        (drf.ParseError(), 400, "malformed_request"),
        (Http404(), 404, "not_found"),
        (DjangoPermissionDenied(), 403, "permission_denied"),
    ],
)
def test_framework_errors_use_the_same_shape(exc, status, code):
    response = errors.exception_handler(exc, {})
    assert response.status_code == status
    assert response.data["code"] == code


def test_throttled_sets_retry_after():
    response = errors.exception_handler(drf.Throttled(wait=12.2), {})
    assert response.status_code == 429
    assert response["Retry-After"] == "13"


def test_drf_validation_errors_are_flattened():
    exc = drf.ValidationError({"a": ["bad"], "nested": {"b": ["worse"]}, "items": [{"c": ["x"]}]})
    response = errors.exception_handler(exc, {})
    assert response.data["field_errors"] == {
        "a": ["bad"],
        "nested.b": ["worse"],
        "items.0.c": ["x"],
    }


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("plain", {"non_field_errors": ["plain"]}),
        (["one", "two"], {"non_field_errors": ["one", "two"]}),
        ({"a": "x"}, {"a": ["x"]}),
    ],
)
def test_flatten_field_errors(detail, expected):
    assert errors.flatten_field_errors(detail) == expected


def test_unexpected_errors_are_generic_and_logged_without_detail(caplog):
    secret = "patient@example.org"
    with caplog.at_level(logging.ERROR, logger="athena.api"):
        response = errors.exception_handler(RuntimeError(secret), {"view": object()})
    assert response.status_code == 500
    assert response.data == {"code": "server_error", "message": mock.ANY}
    assert secret not in str(response.data)
    assert "RuntimeError" in caplog.text


@pytest.mark.django_db
def test_unexpected_error_in_a_view_returns_500_json(as_reader):
    with mock.patch("cases.queries.recent_cases_for_user", side_effect=RuntimeError("boom")):
        response = as_reader.get(f"{API}/cases/recent")
    assert response.status_code == 500
    assert response.json()["code"] == "server_error"
    assert "boom" not in response.content.decode()


@pytest.mark.django_db
def test_wrong_method_is_405_json(as_reader):
    response = as_reader.put(f"{API}/cases/recent", {})
    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"


@pytest.mark.django_db
def test_unknown_api_path_is_not_the_spa(as_reader):
    response = as_reader.get(f"{API}/nope")
    assert response.status_code == 404
