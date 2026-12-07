"""The live database connection is encrypted, verified, and the server
refuses anything weaker. Runs against the athena_db container."""

import socket

import psycopg
import pytest
from django.conf import settings
from django.db import connection

pytestmark = pytest.mark.django_db


def _conninfo(**overrides):
    db = settings.DATABASES["default"]
    params = {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
        "connect_timeout": 5,
        **{k: v for k, v in db["OPTIONS"].items() if k.startswith("ssl")},
    }
    params.update(overrides)
    return {k: v for k, v in params.items() if v is not None}


def test_django_connection_uses_tls_13():
    with connection.cursor() as cursor:
        cursor.execute("SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
        assert cursor.fetchone() == (True, "TLSv1.3")


def test_django_connection_presents_client_certificate():
    with connection.cursor() as cursor:
        cursor.execute("SELECT client_dn FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
        assert "CN=athena_app" in cursor.fetchone()[0]


def test_settings_verify_the_server_identity():
    assert settings.DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"


def test_plaintext_connection_is_refused():
    with pytest.raises(psycopg.OperationalError, match="no encryption"):
        psycopg.connect(**_conninfo(sslmode="disable"))


def test_connection_without_client_certificate_is_refused():
    with pytest.raises(psycopg.OperationalError, match="certificate"):
        psycopg.connect(**_conninfo(sslcert=None, sslkey=None))


def test_server_identity_mismatch_is_refused():
    # Same server, reached by its raw IP, which the certificate does not name:
    # verify-full must refuse (this is what stops a man-in-the-middle).
    ip = socket.gethostbyname(settings.DATABASES["default"]["HOST"])
    with pytest.raises(psycopg.OperationalError, match="does not match host name"):
        psycopg.connect(**_conninfo(host=ip))
