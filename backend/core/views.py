"""HTTP entry points owned by the platform layer."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .health import check_database, check_migrations, run_checks


@never_cache
@require_GET
def liveness(request: HttpRequest) -> JsonResponse:
    """Process is up. Deliberately does not touch the database, so a DB
    outage does not make Kubernetes restart every app pod."""
    return JsonResponse({"status": "ok"})


@never_cache
@require_GET
def readiness(request: HttpRequest) -> JsonResponse:
    """Ready to take traffic only when the database answers and the schema
    matches this code. Migrations are checked only once the DB is up."""
    healthy, results = run_checks([check_database])
    if healthy:
        healthy, more = run_checks([check_migrations])
        results += more
    body = {
        "status": "ok" if healthy else "unavailable",
        "checks": [result.as_dict() for result in results],
    }
    return JsonResponse(body, status=200 if healthy else 503)


def spa_index_path() -> Path:
    return Path(settings.FRONTEND_DIST_DIR) / "index.html"


@require_GET
def spa(request: HttpRequest) -> HttpResponse:
    """Serve the React shell for client-side routes."""
    index = spa_index_path()
    if not index.is_file():
        return HttpResponse(
            "Athena frontend has not been built.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    response = FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    return response
