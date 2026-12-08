"""The shared rate-limit cache lives in PostgreSQL (one table for all pods)."""

from __future__ import annotations

import importlib

import pytest
from django.core.cache import caches
from django.db import connection
from django.test import override_settings

pytestmark = pytest.mark.django_db(transaction=True)
DB_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "athena_cache_test",
    }
}


def table_exists(name: str) -> bool:
    return name in connection.introspection.table_names()


@override_settings(CACHES=DB_CACHE)
def test_migration_creates_cache_table_and_cache_works():
    migration = importlib.import_module("api.migrations.0001_cache_table")
    try:
        with connection.schema_editor() as editor:
            migration.create_cache_table(None, editor)
            migration.create_cache_table(None, editor)  # idempotent
        assert table_exists("athena_cache_test")
        cache = caches.create_connection("default")
        cache.set("throttle_login_1.2.3.4", [1, 2], 60)
        assert cache.get("throttle_login_1.2.3.4") == [1, 2]
    finally:
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS athena_cache_test")


def test_production_settings_use_database_cache():
    from athena.settings import base

    assert base.CACHES["default"]["BACKEND"].endswith("DatabaseCache")
    assert base.REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"] == ["rest_framework.parsers.JSONParser"]
    assert base.REST_FRAMEWORK["EXCEPTION_HANDLER"] == "api.errors.exception_handler"
