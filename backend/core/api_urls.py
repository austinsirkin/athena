"""API routes. Stage 3 adds resources here (cases, users, projects, tags)."""

from django.urls import path

from . import api

app_name = "api"
urlpatterns = [
    path("v1/meta", api.meta, name="meta"),
]
