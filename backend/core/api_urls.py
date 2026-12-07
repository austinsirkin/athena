"""API routes: everything lives under /api/v1/ (see ``api.urls``)."""

from django.urls import include, path

app_name = "api"
urlpatterns = [
    path("v1/", include("api.urls")),
]
