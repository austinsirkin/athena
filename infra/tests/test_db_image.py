"""Behavioural tests for the athena_db image (requires Docker).

Build first:  docker build -t athena_db:test docker/db
Override the tag with ATHENA_DB_IMAGE.
"""

import io
import os
import shutil
import subprocess
import tarfile
import time
import uuid

import pytest

IMAGE = os.environ.get("ATHENA_DB_IMAGE", "athena_db:test")
APP_PW = "app-password-for-tests-0123456789"
SUPER_PW = "superuser-password-for-tests-0123"

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")


def docker(*args, check=True, timeout=120):
    return subprocess.run(  # noqa: S603, S607
        ["docker", *args], capture_output=True, text=True, check=check, timeout=timeout
    )


@pytest.fixture(scope="module", autouse=True)
def _image_present():
    if docker("image", "inspect", IMAGE, check=False).returncode != 0:
        pytest.skip(f"image {IMAGE} not built")


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    from conftest import REPO_ROOT

    out = tmp_path_factory.mktemp("tls")
    subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "gen-certs.sh"), str(out)],
        check=True,
        capture_output=True,
    )
    return out


def tls_volume(src, uid: int, mapping: dict[str, str]) -> str:
    """Docker volume holding ``mapping`` (dest -> src file), owned by uid."""
    volume = f"athena-tls-{uuid.uuid4().hex[:8]}"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for dest, name in mapping.items():
            tar.add(src / name, arcname=dest)
    docker("volume", "create", volume)
    subprocess.run(
        [
            "docker",
            "run",
            "-i",
            "--rm",
            "--user",
            "0:0",
            "--entrypoint",
            "sh",
            "-v",
            f"{volume}:/dst",
            IMAGE,
            "-c",
            f"tar -xf - -C /dst && chown -R {uid}:{uid} /dst && chmod 600 /dst/*",
        ],
        input=buffer.getvalue(),
        check=True,
        capture_output=True,
    )
    return volume


@pytest.fixture(scope="module")
def server_tls(certs):
    volume = tls_volume(certs, 999, {"tls.crt": "db.crt", "tls.key": "db.key", "ca.crt": "ca.crt"})
    yield volume
    docker("volume", "rm", "-f", volume, check=False)


@pytest.fixture(scope="module")
def client_tls(certs):
    volume = tls_volume(
        certs,
        999,
        {"ca.crt": "ca.crt", "client.crt": "db-client.crt", "client.key": "db-client.key"},
    )
    yield volume
    docker("volume", "rm", "-f", volume, check=False)


def run_init_expecting_failure(env: dict[str, str], tls_volume_name: str | None) -> str:
    name = f"athena-db-fail-{uuid.uuid4().hex[:8]}"
    args = ["run", "--name", name]
    if tls_volume_name:
        args += ["-v", f"{tls_volume_name}:/etc/athena/tls:ro"]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    try:
        result = docker(*args, IMAGE, check=False, timeout=120)
        assert result.returncode != 0
        return result.stdout + result.stderr
    finally:
        docker("rm", "-f", name, check=False)


def test_refuses_to_start_without_tls_material():
    logs = run_init_expecting_failure(
        {"POSTGRES_PASSWORD": SUPER_PW, "ATHENA_APP_DB_PASSWORD": APP_PW}, None
    )
    assert "TLS is mandatory" in logs


def test_refuses_to_start_without_app_password(server_tls):
    logs = run_init_expecting_failure({"POSTGRES_PASSWORD": SUPER_PW}, server_tls)
    assert "ATHENA_APP_DB_PASSWORD must be set" in logs


def test_refuses_short_app_password(server_tls):
    logs = run_init_expecting_failure(
        {"POSTGRES_PASSWORD": SUPER_PW, "ATHENA_APP_DB_PASSWORD": "short"}, server_tls
    )
    assert "at least 16 characters" in logs


def test_refuses_invalid_createdb_flag(server_tls):
    logs = run_init_expecting_failure(
        {
            "POSTGRES_PASSWORD": SUPER_PW,
            "ATHENA_APP_DB_PASSWORD": APP_PW,
            "ATHENA_APP_DB_ALLOW_CREATEDB": "yes-please",
        },
        server_tls,
    )
    assert "must be true or false" in logs


@pytest.fixture(scope="module")
def database(server_tls, client_tls):
    """A production-mode athena_db on a private Docker network."""
    suffix = uuid.uuid4().hex[:8]
    network, name = f"athena-test-{suffix}", f"athena-db-{suffix}"
    docker("network", "create", "--internal", network)
    docker(
        "run",
        "-d",
        "--name",
        name,
        "--network",
        network,
        "--network-alias",
        "athena-db",
        "-v",
        f"{server_tls}:/etc/athena/tls:ro",
        "-e",
        f"POSTGRES_PASSWORD={SUPER_PW}",
        "-e",
        f"ATHENA_APP_DB_PASSWORD={APP_PW}",
        IMAGE,
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            state = docker(
                "inspect", "-f", "{{.State.Status}} {{.State.Health.Status}}", name
            ).stdout.strip()
            if state == "running healthy":
                break
            if state.startswith("exited"):
                pytest.fail(f"database exited:\n{docker('logs', name).stderr}")
            time.sleep(1)
        else:
            pytest.fail(f"database never became healthy:\n{docker('logs', name).stderr}")
        yield network, name, client_tls
    finally:
        docker("rm", "-f", name, check=False)
        docker("network", "rm", network, check=False)


def psql_over_tcp(database, user, password, dbname, sql, *, sslmode="verify-full", cert=True):
    network, _, client_tls = database
    env = ["-e", f"PGPASSWORD={password}", "-e", f"PGSSLMODE={sslmode}"]
    env += ["-e", "PGSSLROOTCERT=/tls/ca.crt"]
    if cert:
        env += ["-e", "PGSSLCERT=/tls/client.crt", "-e", "PGSSLKEY=/tls/client.key"]
    else:
        env += ["-e", "PGSSLCERT=/nonexistent", "-e", "PGSSLKEY=/nonexistent"]
    return docker(
        "run",
        "--rm",
        "--network",
        network,
        "-v",
        f"{client_tls}:/tls:ro",
        *env,
        "--entrypoint",
        "psql",
        IMAGE,
        *("-h", "athena-db", "-U", user, "-d", dbname, "-tAc", sql),
        check=False,
    )


def test_app_role_can_use_athena_db(database):
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", "SELECT current_user")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "athena_app"


def test_app_role_is_unprivileged(database):
    sql = (
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
        "FROM pg_roles WHERE rolname = current_user"
    )
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", sql)
    assert result.stdout.strip() == "f|f|f|f"


def test_app_role_can_create_tables_in_its_database(database):
    sql = "CREATE TABLE probe (id int); DROP TABLE probe; SELECT 'ok'"
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", sql)
    assert result.returncode == 0, result.stderr


def test_search_extensions_installed(database):
    sql = "SELECT string_agg(extname, ',' ORDER BY extname) FROM pg_extension"
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", sql)
    assert {"pg_trgm", "btree_gin", "citext", "pg_stat_statements"} <= set(
        result.stdout.strip().split(",")
    )


def test_wrong_password_rejected(database):
    result = psql_over_tcp(database, "athena_app", "wrong-password", "athena_db", "SELECT 1")
    assert result.returncode != 0
    assert "password authentication failed" in result.stderr


def test_superuser_cannot_log_in_over_network(database):
    result = psql_over_tcp(database, "postgres", SUPER_PW, "postgres", "SELECT 1")
    assert result.returncode != 0
    assert "rejects connection" in result.stderr


def test_private_key_installed_with_owner_only_permissions(database):
    _, name, _ = database
    mode = docker("exec", name, "stat", "-c", "%a %u", "/var/run/postgresql/tls/tls.key")
    assert mode.stdout.strip() == "600 999"


def test_app_role_cannot_reach_maintenance_database(database):
    result = psql_over_tcp(database, "athena_app", APP_PW, "postgres", "SELECT 1")
    assert result.returncode != 0
    assert "permission denied" in result.stderr


def test_app_role_cannot_create_databases(database):
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", "CREATE DATABASE nope")
    assert result.returncode != 0
    assert "permission denied" in result.stderr


def test_connection_is_tls13_with_client_certificate(database):
    sql = "SELECT ssl, version, client_dn FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", sql)
    assert result.returncode == 0, result.stderr
    ssl, version, client_dn = result.stdout.strip().split("|")
    assert (ssl, version) == ("t", "TLSv1.3")
    assert "CN=athena_app" in client_dn


def test_plaintext_connection_rejected(database):
    result = psql_over_tcp(
        database, "athena_app", APP_PW, "athena_db", "SELECT 1", sslmode="disable"
    )
    assert result.returncode != 0
    assert "no encryption" in result.stderr


def test_tls_without_client_certificate_rejected(database):
    result = psql_over_tcp(database, "athena_app", APP_PW, "athena_db", "SELECT 1", cert=False)
    assert result.returncode != 0
    assert "certificate" in result.stderr


def test_server_runs_as_postgres_user(database):
    _, name, _ = database
    assert docker("exec", name, "id", "-u").stdout.strip() == "999"


def test_no_host_port_published(database):
    _, name, _ = database
    assert docker("port", name).stdout.strip() == ""
