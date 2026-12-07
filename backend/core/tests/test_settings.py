"""Settings modules must refuse unsafe configurations at import time."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]
BASE_ENV = {
    "PATH": os.environ.get("PATH", ""),
    "POSTGRES_HOST": "db",
    "POSTGRES_DB": "athena_db",
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
}


def _import_settings(module: str, extra: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - fixed interpreter and arguments
        [sys.executable, "-c", f"import {module}"],
        cwd=BACKEND_DIR,
        env={**BASE_ENV, **extra},
        capture_output=True,
        text=True,
        check=False,
    )


def test_production_imports_with_required_env():
    result = _import_settings("athena.settings.production", {"DJANGO_SECRET_KEY": "x" * 50})
    assert result.returncode == 0, result.stderr


def test_production_requires_secret_key():
    result = _import_settings("athena.settings.production", {})
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_production_refuses_debug():
    result = _import_settings(
        "athena.settings.production",
        {"DJANGO_SECRET_KEY": "x" * 50, "DJANGO_DEBUG": "true"},
    )
    assert result.returncode != 0
    assert "DJANGO_DEBUG must be false" in result.stderr


@pytest.mark.parametrize("var", ["POSTGRES_HOST", "POSTGRES_PASSWORD"])
def test_production_requires_database_settings(var):
    env = {k: v for k, v in BASE_ENV.items() if k != var}
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import athena.settings.production"],
        cwd=BACKEND_DIR,
        env={**env, "DJANGO_SECRET_KEY": "x" * 50},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert var in result.stderr


def test_django_system_checks_pass_for_production(tmp_path):
    result = subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", "check", "--fail-level", "ERROR"],
        cwd=BACKEND_DIR,
        env={
            **BASE_ENV,
            "DJANGO_SETTINGS_MODULE": "athena.settings.production",
            "DJANGO_SECRET_KEY": "x" * 50,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
