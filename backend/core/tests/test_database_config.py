import pytest
from django.core.exceptions import ImproperlyConfigured

from athena.config.database import postgres_config

REQUIRED = {
    "POSTGRES_HOST": "athena-db",
    "POSTGRES_DB": "athena_db",
    "POSTGRES_USER": "athena_app",
    "POSTGRES_PASSWORD": "secret",
    "POSTGRES_SSLROOTCERT": "/tls/ca.crt",
}


def test_minimal_config_uses_safe_defaults():
    cfg = postgres_config(REQUIRED)
    assert cfg["ENGINE"] == "django.db.backends.postgresql"
    assert cfg["HOST"] == "athena-db"
    assert cfg["PORT"] == 5432
    assert cfg["NAME"] == "athena_db"
    assert cfg["CONN_HEALTH_CHECKS"] is True
    assert cfg["OPTIONS"]["connect_timeout"] == 5
    assert cfg["OPTIONS"]["sslmode"] == "verify-full"
    assert cfg["OPTIONS"]["sslrootcert"] == "/tls/ca.crt"
    assert "sslcert" not in cfg["OPTIONS"]
    assert cfg["OPTIONS"]["options"] == "-c statement_timeout=30000"


@pytest.mark.parametrize("missing", sorted(set(REQUIRED) - {"POSTGRES_SSLROOTCERT"}))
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


@pytest.mark.parametrize("mode", ["verify-full", "verify-ca"])
def test_verifying_modes_require_a_ca(mode):
    env = {k: v for k, v in REQUIRED.items() if k != "POSTGRES_SSLROOTCERT"}
    with pytest.raises(ImproperlyConfigured, match="POSTGRES_SSLROOTCERT is required"):
        postgres_config({**env, "POSTGRES_SSLMODE": mode})


def test_non_verifying_mode_needs_no_ca():
    env = {k: v for k, v in REQUIRED.items() if k != "POSTGRES_SSLROOTCERT"}
    cfg = postgres_config({**env, "POSTGRES_SSLMODE": "require"})
    assert cfg["OPTIONS"]["sslmode"] == "require"
    assert "sslrootcert" not in cfg["OPTIONS"]


def test_client_certificate_is_passed_through():
    cfg = postgres_config(
        {**REQUIRED, "POSTGRES_SSLCERT": "/tls/c.crt", "POSTGRES_SSLKEY": "/tls/c.key"}
    )
    assert cfg["OPTIONS"]["sslcert"] == "/tls/c.crt"
    assert cfg["OPTIONS"]["sslkey"] == "/tls/c.key"


@pytest.mark.parametrize("only", ["POSTGRES_SSLCERT", "POSTGRES_SSLKEY"])
def test_client_cert_and_key_must_come_together(only):
    with pytest.raises(ImproperlyConfigured, match="must be set together"):
        postgres_config({**REQUIRED, only: "/tls/x"})
