from unittest import mock

import pytest
from django.test import Client, override_settings

from core.health import CheckResult


@pytest.fixture
def client():
    return Client()


def test_liveness_does_not_touch_database(client):
    with mock.patch("core.views.check_database") as check:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    check.assert_not_called()
    assert "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
def test_readiness_ok_with_database_and_migrations(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert [check["name"] for check in body["checks"]] == ["database", "migrations"]


def test_readiness_returns_503_when_migrations_pending(client):
    ok_db = CheckResult("database", True, "ok")
    pending = CheckResult("migrations", False, "3 pending")
    with (
        mock.patch("core.views.check_database", return_value=ok_db),
        mock.patch("core.views.check_migrations", return_value=pending),
    ):
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"][1] == pending.as_dict()


def test_readiness_returns_503_when_database_down(client):
    failing = CheckResult("database", False, "unavailable")
    with (
        mock.patch("core.views.check_database", return_value=failing),
        mock.patch("core.views.check_migrations") as migrations,
    ):
        response = client.get("/readyz")
    migrations.assert_not_called()
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"] == [failing.as_dict()]


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_probes_reject_non_get(client, path):
    assert client.post(path).status_code == 405


def test_unknown_host_is_rejected(client):
    response = client.get("/healthz", HTTP_HOST="evil.example.com")
    assert response.status_code == 400


def test_spa_returns_503_when_frontend_missing(client, tmp_path):
    with override_settings(FRONTEND_DIST_DIR=tmp_path):
        response = client.get("/cases/ABC-1")
    assert response.status_code == 503
    assert b"not been built" in response.content


def test_spa_serves_index_for_client_routes(client, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Athena</title>")
    with override_settings(FRONTEND_DIST_DIR=tmp_path):
        response = client.get("/projects/xyz")
    assert response.status_code == 200
    assert b"<title>Athena</title>" in b"".join(response.streaming_content)
    assert response["Content-Type"].startswith("text/html")


def test_api_paths_do_not_fall_through_to_spa(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_api_meta_is_public_json(client):
    response = client.get("/api/v1/meta")
    assert response.status_code == 200
    assert response.json()["name"] == "Athena"


def test_api_meta_rejects_post(client):
    assert client.post("/api/v1/meta").status_code in (403, 405)


def test_security_headers_present(client):
    response = client.get("/healthz")
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Referrer-Policy"] == "same-origin"
