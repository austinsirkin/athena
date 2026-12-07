"""Custom field (EAV) definitions over HTTP."""

from __future__ import annotations

import pytest

from .conftest import API

pytestmark = pytest.mark.django_db


def define(client, **overrides):
    payload = {"entity_type": "case", "key": "ward", "label": "Ward", "data_type": "text"}
    return client.post(f"{API}/attributes", {**payload, **overrides})


def test_admin_defines_and_lists_fields(as_admin, as_reader):
    response = define(as_admin)
    assert response.status_code == 201, response.content
    assert response.json()["id"].startswith("A")
    define(as_admin, entity_type="project", key="budget", label="Budget", data_type="number")
    cases_only = as_reader.get(f"{API}/attributes", {"entity": "case"}).json()["results"]
    assert [d["key"] for d in cases_only] == ["ward"]
    everything = as_reader.get(f"{API}/attributes").json()["results"]
    assert {d["key"] for d in everything} == {"ward", "budget"}


def test_choice_field_needs_options(as_admin):
    response = define(as_admin, data_type="choice")
    assert response.status_code == 400
    assert "choices" in response.json()["field_errors"]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"key": "Bad Key"}, "key"),
        ({"data_type": "blob"}, "data_type"),
        ({"entity_type": "planet"}, "entity_type"),
        ({"label": ""}, "label"),
    ],
)
def test_definition_validation(as_admin, overrides, field):
    response = define(as_admin, **overrides)
    assert response.status_code == 400
    assert field in response.json()["field_errors"]


def test_duplicate_key_conflicts(as_admin):
    define(as_admin)
    assert define(as_admin).status_code == 409


def test_non_admins_cannot_define(as_creator):
    assert define(as_creator).status_code == 403


def test_admin_updates_label_but_not_key(as_admin):
    field_id = define(as_admin).json()["id"]
    ok = as_admin.patch(f"{API}/attributes/{field_id}", {"label": "Hospital ward"})
    assert ok.json()["label"] == "Hospital ward"
    refused = as_admin.patch(f"{API}/attributes/{field_id}", {"key": "other"})
    assert refused.status_code == 400


def test_retired_fields_hidden_by_default(as_admin):
    field_id = define(as_admin).json()["id"]
    as_admin.patch(f"{API}/attributes/{field_id}", {"is_active": False})
    assert as_admin.get(f"{API}/attributes").json()["results"] == []
    shown = as_admin.get(f"{API}/attributes", {"include_inactive": "1"}).json()["results"]
    assert [d["id"] for d in shown] == [field_id]


def test_invalid_entity_filter_is_400(as_reader):
    assert as_reader.get(f"{API}/attributes", {"entity": "planet"}).status_code == 400


def test_unknown_definition_is_404(as_reader):
    assert as_reader.get(f"{API}/attributes/AAAAAAAAAAA").status_code == 404


def test_definition_detail(as_reader, as_admin):
    field_id = define(as_admin).json()["id"]
    assert as_reader.get(f"{API}/attributes/{field_id}").json()["key"] == "ward"
