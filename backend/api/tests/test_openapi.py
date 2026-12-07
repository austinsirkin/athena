"""The committed OpenAPI document must match the code, and must be valid."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.core.management import call_command

from .conftest import API

COMMITTED = Path(__file__).resolve().parents[3] / "docs" / "openapi.json"


def generate(tmp_path) -> dict:
    out = tmp_path / "openapi.json"
    call_command(
        "spectacular",
        "--format",
        "openapi-json",
        "--file",
        str(out),
        "--validate",
        "--fail-on-warn",
    )
    return json.loads(out.read_text())


def test_committed_schema_is_up_to_date(tmp_path):
    if not COMMITTED.is_file():
        pytest.skip("docs/openapi.json is not shipped in this image")
    assert json.loads(COMMITTED.read_text()) == generate(tmp_path), (
        "docs/openapi.json is stale: run `make openapi`"
    )


def test_schema_has_no_integer_ids(tmp_path):
    schema = generate(tmp_path)
    for name, component in schema["components"]["schemas"].items():
        props = component.get("properties", {})
        if "id" in props:
            assert props["id"]["type"] == "string", name


def test_schema_endpoint_is_public(db, anon):
    response = anon.get(f"{API}/schema", HTTP_ACCEPT="application/json")
    assert response.status_code == 200
    assert "/api/v1/cases" in json.loads(response.content)["paths"]
