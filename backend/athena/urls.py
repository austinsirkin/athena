"""Root URL configuration.

``/api/`` is reserved for the REST API (see ``core.api_urls``), ``/admin/`` for Django
admin, health probes live at ``/healthz`` and ``/readyz``, and every other
path falls through to the React single-page app.
"""

from django.contrib import admin
from django.urls import include, path, re_path

from core import views

urlpatterns = [
    path("healthz", views.liveness, name="healthz"),
    path("readyz", views.readiness, name="readyz"),
    path("admin/", admin.site.urls),
    path("api/", include("core.api_urls")),
    re_path(r"^(?!api/|admin/|static/|media/).*$", views.spa, name="spa"),
]
