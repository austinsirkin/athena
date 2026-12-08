"""Invariants of compose.yaml, the Docker-only quick run."""

from __future__ import annotations

import re

import pytest
import yaml
from conftest import REPO_ROOT


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load((REPO_ROOT / "compose.yaml").read_text())


def service(compose: dict, name: str) -> dict:
    return compose["services"][name]


def db_image_from_dockerfile() -> str:
    text = (REPO_ROOT / "docker/db/Dockerfile").read_text()
    match = re.search(r"^ARG POSTGRES_IMAGE=(\S+)$", text, re.MULTILINE)
    assert match, "docker/db/Dockerfile names its PostgreSQL image"
    return match.group(1)


def test_database_uses_the_same_pinned_postgres_as_athena_db(compose):
    image = service(compose, "db")["image"]
    assert image == db_image_from_dockerfile()
    assert "@sha256:" in image


def test_database_is_not_published(compose):
    assert "ports" not in service(compose, "db")


def test_app_is_published_on_loopback_only(compose):
    ports = service(compose, "app")["ports"]
    assert ports == ["127.0.0.1:8000:8000"]


def test_app_waits_for_a_healthy_database(compose):
    assert service(compose, "app")["depends_on"]["db"]["condition"] == "service_healthy"
    assert "healthcheck" in service(compose, "db")
    assert "healthcheck" in service(compose, "app")


def test_app_never_runs_with_debug_or_production_settings(compose):
    env = service(compose, "app")["environment"]
    assert env["DJANGO_DEBUG"] == "false"
    assert env["DJANGO_SETTINGS_MODULE"] == "athena.settings.development"


def test_app_runs_migrations_before_serving(compose):
    command = " ".join(service(compose, "app")["command"])
    assert command.index("migrate") < command.index("runserver")


def test_passwords_match_and_are_marked_local_only(compose):
    db = service(compose, "db")["environment"]
    app = service(compose, "app")["environment"]
    assert db["POSTGRES_PASSWORD"] == app["POSTGRES_PASSWORD"]
    assert "local-only" in db["POSTGRES_PASSWORD"]
    assert db["POSTGRES_USER"] == app["POSTGRES_USER"]
    assert db["POSTGRES_DB"] == app["POSTGRES_DB"]


def test_data_lives_in_a_named_volume(compose):
    assert "db-data" in compose["volumes"]
    assert any(v.startswith("db-data:") for v in service(compose, "db")["volumes"])
