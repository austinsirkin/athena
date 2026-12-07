"""Gunicorn settings, all overridable through GUNICORN_* environment variables.

The app serves HTTPS only. GUNICORN_CERTFILE and GUNICORN_KEYFILE are
required; Gunicorn refuses to start without them rather than fall back to
plain HTTP.
"""

import multiprocessing
import os
import ssl


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")  # noqa: S104 - inside the pod network
workers = _int("GUNICORN_WORKERS", min(multiprocessing.cpu_count() * 2 + 1, 4))
threads = _int("GUNICORN_THREADS", 4)
worker_class = "gthread"
timeout = _int("GUNICORN_TIMEOUT", 30)
graceful_timeout = _int("GUNICORN_GRACEFUL_TIMEOUT", 25)
keepalive = 5
max_requests = _int("GUNICORN_MAX_REQUESTS", 2000)
max_requests_jitter = 200
worker_tmp_dir = "/dev/shm"  # noqa: S108 - tmpfs; root filesystem is read-only
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "127.0.0.1")
limit_request_line = 8190
limit_request_fields = 100


# --- TLS (mandatory) ---------------------------------------------------------
def _tls_files() -> tuple[str, str]:
    cert = os.environ.get("GUNICORN_CERTFILE", "").strip()
    key = os.environ.get("GUNICORN_KEYFILE", "").strip()
    missing = [n for n, v in (("GUNICORN_CERTFILE", cert), ("GUNICORN_KEYFILE", key)) if not v]
    if missing:
        raise RuntimeError(f"HTTPS is mandatory: set {' and '.join(missing)}.")
    for path in (cert, key):
        if not os.path.isfile(path):
            raise RuntimeError(f"TLS file not found: {path}")
    return cert, key


def ssl_context(config, default_ssl_context_factory):
    """TLS 1.2+ only, modern ciphers (Python's secure defaults)."""
    context = default_ssl_context_factory()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


certfile, keyfile = _tls_files()
