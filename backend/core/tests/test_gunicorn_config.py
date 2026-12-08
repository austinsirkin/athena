"""gunicorn.conf.py must refuse to serve without TLS."""

import os
import runpy
import ssl
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

CONF = Path(__file__).resolve().parents[2] / "gunicorn.conf.py"


def load(monkeypatch, **env):
    for name in ("GUNICORN_CERTFILE", "GUNICORN_KEYFILE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return runpy.run_path(str(CONF))


@pytest.fixture
def tls_files(tmp_path):
    cert, key = tmp_path / "tls.crt", tmp_path / "tls.key"
    cert.write_text("cert")
    key.write_text("key")
    return str(cert), str(key)


def test_refuses_to_start_without_certificate(monkeypatch):
    with pytest.raises(RuntimeError, match="GUNICORN_CERTFILE and GUNICORN_KEYFILE"):
        load(monkeypatch)


def test_refuses_when_only_cert_given(monkeypatch, tls_files):
    with pytest.raises(RuntimeError, match="set GUNICORN_KEYFILE"):
        load(monkeypatch, GUNICORN_CERTFILE=tls_files[0])


def test_refuses_missing_files(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="TLS file not found"):
        load(
            monkeypatch,
            GUNICORN_CERTFILE=str(tmp_path / "nope.crt"),
            GUNICORN_KEYFILE=str(tmp_path / "nope.key"),
        )


def _config(tls_files):
    return SimpleNamespace(certfile=tls_files[0], keyfile=tls_files[1])


def test_tls_configured(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])
    assert (conf["certfile"], conf["keyfile"]) == tls_files
    context = mock.Mock()
    result = conf["ssl_context"](_config(tls_files), lambda: context)
    assert result is context
    assert result.minimum_version == ssl.TLSVersion.TLSv1_2


def test_context_is_reused_while_files_are_unchanged(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])
    factory = mock.Mock(side_effect=lambda: mock.Mock())
    first = conf["ssl_context"](_config(tls_files), factory)
    second = conf["ssl_context"](_config(tls_files), factory)
    assert first is second
    assert factory.call_count == 1


def _renew(path):
    # Kubernetes replaces Secret files atomically: new inode, new content.
    tmp = Path(path).with_suffix(".new")
    tmp.write_text("renewed certificate content")
    os.replace(tmp, path)


def test_renewed_certificate_is_loaded_without_restart(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])
    factory = mock.Mock(side_effect=lambda: mock.Mock())
    first = conf["ssl_context"](_config(tls_files), factory)
    _renew(tls_files[0])
    second = conf["ssl_context"](_config(tls_files), factory)
    assert second is not first
    assert factory.call_count == 2


def test_bad_renewal_keeps_serving_previous_certificate(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])
    good = mock.Mock()
    first = conf["ssl_context"](_config(tls_files), lambda: good)
    _renew(tls_files[1])

    def broken():
        raise ssl.SSLError("key does not match certificate")

    assert conf["ssl_context"](_config(tls_files), broken) is first


def test_unloadable_certificate_at_startup_raises(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])

    def broken():
        raise ssl.SSLError("bad certificate")

    with pytest.raises(ssl.SSLError):
        conf["ssl_context"](_config(tls_files), broken)


def test_missing_file_at_startup_raises(monkeypatch, tls_files):
    conf = load(monkeypatch, GUNICORN_CERTFILE=tls_files[0], GUNICORN_KEYFILE=tls_files[1])
    os.remove(tls_files[0])
    with pytest.raises(OSError):
        conf["ssl_context"](_config(tls_files), mock.Mock())


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [("GUNICORN_WORKERS", "abc", 2), ("GUNICORN_WORKERS", "0", 1), ("GUNICORN_WORKERS", "6", 6)],
)
def test_int_settings_fall_back_safely(monkeypatch, tls_files, name, value, expected):
    conf = load(
        monkeypatch,
        GUNICORN_CERTFILE=tls_files[0],
        GUNICORN_KEYFILE=tls_files[1],
        **{name: value},
    )
    assert conf["_int"](name, 2) == expected
