import pytest
from django.core.exceptions import ImproperlyConfigured

from athena.config.database import postgres_config

REQUIRED = {
    "POSTGRES_HOST": "athena-db",
    "POSTGRES_DB": "athena_db",
    "POSTGRES_USER": "athena_app",
    "POSTGRES_PASSWORD": "secret",
}


def test_minimal_config_uses_safe_defaults():
    cfg = postgres_config(REQUIRED)
    assert cfg["ENGINE"] == "django.db.backends.postgresql"
    assert cfg["HOST"] == "athena-db"
    assert cfg["PORT"] == 5432
    assert cfg["NAME"] == "athena_db"
    assert cfg["CONN_HEALTH_CHECKS"] is True
    assert cfg["OPTIONS"]["connect_timeout"] == 5
    assert cfg["OPTIONS"]["sslmode"] == "prefer"
    assert cfg["OPTIONS"]["options"] == "-c statement_timeout=30000"


@pytest.mark.parametrize("missing", sorted(REQUIRED))
def test_each_required_variable_is_enforced(missing):
    partial = {k: v for k, v in REQUIRED.items() if k != missing}
    with pytest.raises(ImproperlyConfigured, match=missing):
        postgres_config(partial)


@pytest.mark.parametrize("port", ["0", "65536", "abc"])
def test_invalid_port_rejected(port):
    with pytest.raises(ImproperlyConfigured, match="POSTGRES_PORT"):
        postgres_config({**REQUIRED, "POSTGRES_PORT": port})


def test_invalid_sslmode_rejected():
    with pytest.raises(ImproperlyConfigured, match="POSTGRES_SSLMODE"):
        postgres_config({**REQUIRED, "POSTGRES_SSLMODE": "sometimes"})


def test_overrides_are_applied():
    cfg = postgres_config(
        {
            **REQUIRED,
            "POSTGRES_PORT": "6543",
            "POSTGRES_SSLMODE": "verify-full",
            "POSTGRES_CONN_MAX_AGE": "0",
            "POSTGRES_STATEMENT_TIMEOUT_MS": "1000",
        }
    )
    assert cfg["PORT"] == 6543
    assert cfg["OPTIONS"]["sslmode"] == "verify-full"
    assert cfg["CONN_MAX_AGE"] == 0
    assert cfg["OPTIONS"]["options"] == "-c statement_timeout=1000"
