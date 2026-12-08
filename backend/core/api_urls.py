"""API routes: everything lives under /api/v1/ (see ``api.urls``).

Any other path under /api/ answers with the API's JSON error shape rather
than an HTML page, so clients always get ``{code, message}``.
"""

from django.http import JsonResponse
from django.urls import include, path, re_path


def api_not_found(request, *args, **kwargs) -> JsonResponse:
    return JsonResponse({"code": "not_found", "message": "No such API endpoint."}, status=404)


app_name = "api"
urlpatterns = [
    path("v1/", include("api.urls")),
    re_path(r"^.*$", api_not_found, name="not-found"),
]
