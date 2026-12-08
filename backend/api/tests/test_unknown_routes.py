"""Unknown paths under /api/ answer with the API's JSON error, never HTML."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "path",
    [
        "/api/",
        "/api/v2/cases",
        "/api/v1/nope",
        "/api/v1/cases/CAAAAAAAAAA/nope",
        "/api/v1/cases/..%2F..%2Fmeta",
        "/api/v1/cases/a/b/c/d",
    ],
)
def test_unknown_api_path_is_a_json_404(anon, path):
    response = anon.get(path)
    assert response.status_code == 404
    assert response["Content-Type"].startswith("application/json")
    assert response.json() == {"code": "not_found", "message": "No such API endpoint."}


def test_spa_still_serves_other_paths(anon):
    assert anon.get("/cases/whatever").status_code in (200, 503)
