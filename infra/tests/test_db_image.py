"""Behavioural tests for the athena_db image (requires Docker).

Build first:  docker build -t athena_db:test docker/db
Override the tag with ATHENA_DB_IMAGE.
"""

import hashlib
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
BACKUP_PW = "backup-password-for-tests-012345"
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
    docker("volume", "create", volume)
    fill_volume(volume, src, uid, mapping)
    return volume


def fill_volume(volume: str, src, uid: int, mapping: dict[str, str]) -> None:
    """(Re)write files into an existing volume, as a Secret update would."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for dest, name in mapping.items():
            tar.add(src / name, arcname=dest)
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
        "-e",
        f"ATHENA_BACKUP_DB_PASSWORD={BACKUP_PW}",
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


# --- Encrypted backups (athena-backup.sh) ------------------------------------


@pytest.fixture(scope="module")
def backup_keys(tmp_path_factory):
    out = tmp_path_factory.mktemp("age")
    identity = docker("run", "--rm", "--entrypoint", "age-keygen", IMAGE).stdout
    (out / "identity.txt").write_text(identity)
    public = next(
        line.split(": ", 1)[1] for line in identity.splitlines() if line.startswith("# public key")
    )
    (out / "recipients.txt").write_text(public + "\n")
    other = docker("run", "--rm", "--entrypoint", "age-keygen", IMAGE).stdout
    (out / "other-identity.txt").write_text(other)
    return out


@pytest.fixture(scope="module")
def backup_volumes(certs, backup_keys):
    tls = tls_volume(
        certs,
        999,
        {"ca.crt": "ca.crt", "client.crt": "db-backup.crt", "client.key": "db-backup.key"},
    )
    keys = tls_volume(
        backup_keys,
        999,
        {"recipients.txt": "recipients.txt", "bad.txt": "identity.txt"},
    )
    yield tls, keys
    docker("volume", "rm", "-f", tls, keys, check=False)


@pytest.fixture
def backups_dir():
    volume = f"athena-backups-{uuid.uuid4().hex[:8]}"
    docker("volume", "create", volume)
    docker(
        "run",
        "--rm",
        "--user",
        "0:0",
        "--entrypoint",
        "chown",
        "-v",
        f"{volume}:/b",
        IMAGE,
        "999:999",
        "/b",
    )
    yield volume
    docker("volume", "rm", "-f", volume, check=False)


def run_backup(database, backup_volumes, backups, *, password=BACKUP_PW, **env):
    network, _, _ = database
    tls, keys = backup_volumes
    settings = {
        "PGHOST": "athena-db",
        "PGDATABASE": "athena_db",
        "PGUSER": "athena_backup",
        "PGPASSWORD": password,
        "PGSSLMODE": "verify-full",
        "PGSSLROOTCERT": "/tls/ca.crt",
        "PGSSLCERT": "/tls/client.crt",
        "PGSSLKEY": "/tls/client.key",
        "PGCONNECT_TIMEOUT": "5",
        "BACKUP_DIR": "/backups",
        "BACKUP_RECIPIENTS_FILE": "/keys/recipients.txt",
        **env,
    }
    args = ["run", "--rm", "--network", network, "--read-only", "--tmpfs", "/tmp"]
    args += ["-v", f"{tls}:/tls:ro", "-v", f"{keys}:/keys:ro", "-v", f"{backups}:/backups"]
    for key, value in settings.items():
        args += ["-e", f"{key}={value}"]
    return docker(*args, "--entrypoint", "athena-backup.sh", IMAGE, check=False, timeout=180)


def list_backups(volume):
    out = docker("run", "--rm", "-v", f"{volume}:/b:ro", "--entrypoint", "ls", IMAGE, "-1", "/b")
    return sorted(out.stdout.split())


def read_backup(volume, name) -> bytes:
    return subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{volume}:/b:ro",
            "--entrypoint",
            "cat",
            IMAGE,
            f"/b/{name}",
        ],
        capture_output=True,
        check=True,
    ).stdout


def decrypt(data: bytes, identity_path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "-v",
            f"{identity_path}:/identity:ro",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--entrypoint",
            "age",
            IMAGE,
            "--decrypt",
            "--identity",
            "/identity",
        ],
        input=data,
        capture_output=True,
        check=False,
    )


def test_backup_role_is_read_only(database, backup_volumes):
    network, _, _ = database
    tls, _ = backup_volumes
    base = [
        "run",
        "--rm",
        "--network",
        network,
        "-v",
        f"{tls}:/tls:ro",
        "-e",
        f"PGPASSWORD={BACKUP_PW}",
        "-e",
        "PGSSLMODE=verify-full",
        "-e",
        "PGSSLROOTCERT=/tls/ca.crt",
        "-e",
        "PGSSLCERT=/tls/client.crt",
        "-e",
        "PGSSLKEY=/tls/client.key",
        "--entrypoint",
        "psql",
        IMAGE,
        "-h",
        "athena-db",
        "-U",
        "athena_backup",
        "-d",
        "athena_db",
        "-tAc",
    ]
    read = docker(*base, "SELECT count(*) FROM pg_class", check=False)
    assert read.returncode == 0, read.stderr
    write = docker(*base, "CREATE TABLE should_fail (id int)", check=False)
    assert write.returncode != 0
    assert "read-only transaction" in write.stderr


def test_backup_is_encrypted_checksummed_and_decryptable(
    database, backup_volumes, backups_dir, backup_keys
):
    result = run_backup(database, backup_volumes, backups_dir)
    assert result.returncode == 0, result.stderr
    files = list_backups(backups_dir)
    (dump,) = [f for f in files if f.endswith(".dump.age")]
    assert f"{dump}.sha256" in files
    assert not [f for f in files if f.endswith(".partial")]
    data = read_backup(backups_dir, dump)
    assert data.startswith(b"age-encryption.org/v1")
    assert b"PGDMP" not in data
    checksum = read_backup(backups_dir, f"{dump}.sha256").decode().split()[0]
    assert checksum == hashlib.sha256(data).hexdigest()
    plain = decrypt(data, backup_keys / "identity.txt")
    assert plain.returncode == 0, plain.stderr
    assert plain.stdout.startswith(b"PGDMP")


def test_backup_cannot_be_decrypted_with_another_key(
    database, backup_volumes, backups_dir, backup_keys
):
    assert run_backup(database, backup_volumes, backups_dir).returncode == 0
    (dump,) = [f for f in list_backups(backups_dir) if f.endswith(".dump.age")]
    result = decrypt(read_backup(backups_dir, dump), backup_keys / "other-identity.txt")
    assert result.returncode != 0


def test_backup_and_restore_round_trip(database, backup_volumes, backups_dir, backup_keys):
    _, name, _ = database
    marker = f"restore-marker-{uuid.uuid4().hex}"
    setup = psql_over_tcp(
        database,
        "athena_app",
        APP_PW,
        "athena_db",
        f"CREATE TABLE restore_probe (note text); INSERT INTO restore_probe VALUES ('{marker}')",
    )
    assert setup.returncode == 0, setup.stderr
    try:
        assert run_backup(database, backup_volumes, backups_dir).returncode == 0
        (dump,) = [f for f in list_backups(backups_dir) if f.endswith(".dump.age")]
        data = read_backup(backups_dir, dump)
        assert marker.encode() not in data
        dropped = psql_over_tcp(
            database, "athena_app", APP_PW, "athena_db", "DROP TABLE restore_probe"
        )
        assert dropped.returncode == 0, dropped.stderr
        plain = decrypt(data, backup_keys / "identity.txt")
        assert plain.returncode == 0
        restore = subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                name,
                "pg_restore",
                "--username=postgres",
                "--dbname=athena_db",
                "--clean",
                "--if-exists",
                "--no-owner",
                "--role=athena_app",
                "--single-transaction",
                "--exit-on-error",
            ],
            input=plain.stdout,
            capture_output=True,
            check=False,
        )
        assert restore.returncode == 0, restore.stderr.decode()
        check = psql_over_tcp(
            database, "athena_app", APP_PW, "athena_db", "SELECT note FROM restore_probe"
        )
        assert check.stdout.strip() == marker
    finally:
        psql_over_tcp(
            database, "athena_app", APP_PW, "athena_db", "DROP TABLE IF EXISTS restore_probe"
        )


def test_retention_keeps_newest(database, backup_volumes, backups_dir):
    for _ in range(3):
        assert (
            run_backup(database, backup_volumes, backups_dir, BACKUP_RETENTION_COUNT="2").returncode
            == 0
        )
        time.sleep(1.1)  # names carry a one-second timestamp
    dumps = [f for f in list_backups(backups_dir) if f.endswith(".dump.age")]
    assert len(dumps) == 2
    assert len([f for f in list_backups(backups_dir) if f.endswith(".sha256")]) == 2


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"BACKUP_RECIPIENTS_FILE": "/keys/missing.txt"}, "missing or empty"),
        ({"BACKUP_RECIPIENTS_FILE": "/keys/bad.txt"}, "no valid age public key"),
        ({"BACKUP_RETENTION_COUNT": "0"}, "positive integer"),
        ({"PGHOST": ""}, "PGHOST is not set"),
    ],
)
def test_backup_refuses_bad_configuration(database, backup_volumes, backups_dir, env, message):
    result = run_backup(database, backup_volumes, backups_dir, **env)
    assert result.returncode != 0
    assert message in result.stderr
    assert list_backups(backups_dir) == []


def test_backup_fails_cleanly_when_database_rejects_it(database, backup_volumes, backups_dir):
    result = run_backup(database, backup_volumes, backups_dir, password="wrong-password-000000")
    assert result.returncode != 0
    assert "password authentication failed" in result.stderr
    assert list_backups(backups_dir) == []  # no partial or empty file left behind


# --- Certificate renewal without restart (athena-entrypoint.sh watcher) -------


def reissue(certs, tmp_path):
    """New leaf certificates from the same CA, as cert-manager would issue."""
    from conftest import REPO_ROOT

    out = tmp_path / uuid.uuid4().hex[:6]
    out.mkdir()
    for name in ("ca.crt", "ca.key"):
        (out / name).write_bytes((certs / name).read_bytes())
    subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "gen-certs.sh"), str(out)],
        check=True,
        capture_output=True,
    )
    return out


def served_serial(name: str) -> str:
    result = docker(
        "exec",
        name,
        "sh",
        "-c",
        "openssl s_client -starttls postgres -connect 127.0.0.1:5432 </dev/null 2>/dev/null"
        " | openssl x509 -noout -serial",
        check=False,
    )
    return result.stdout.strip().removeprefix("serial=")


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.5)
    return False


@pytest.fixture
def renewing_db(certs):
    volume = tls_volume(certs, 999, {"tls.crt": "db.crt", "tls.key": "db.key", "ca.crt": "ca.crt"})
    name = f"athena-db-renew-{uuid.uuid4().hex[:8]}"
    docker(
        "run",
        "-d",
        "--name",
        name,
        "--network",
        "none",
        "-v",
        f"{volume}:/etc/athena/tls:ro",
        "-e",
        f"POSTGRES_PASSWORD={SUPER_PW}",
        "-e",
        f"ATHENA_APP_DB_PASSWORD={APP_PW}",
        "-e",
        "ATHENA_TLS_RELOAD_INTERVAL=1",
        IMAGE,
    )
    try:
        assert wait_for(lambda: served_serial(name), timeout=90), docker("logs", name).stderr
        yield name, volume
    finally:
        docker("rm", "-f", name, check=False)
        docker("volume", "rm", "-f", volume, check=False)


def started_at(name):
    return docker("inspect", "-f", "{{.State.StartedAt}} {{.RestartCount}}", name).stdout


def test_renewed_certificate_is_served_without_restart(renewing_db, certs, tmp_path):
    name, volume = renewing_db
    before, started = served_serial(name), started_at(name)
    renewed = reissue(certs, tmp_path)
    expected = (
        subprocess.run(
            ["openssl", "x509", "-noout", "-serial", "-in", str(renewed / "db.crt")],
            capture_output=True,
            text=True,
            check=True,
        )
        .stdout.strip()
        .removeprefix("serial=")
    )
    assert expected != before
    fill_volume(
        volume, renewed, 999, {"tls.crt": "db.crt", "tls.key": "db.key", "ca.crt": "ca.crt"}
    )
    assert wait_for(lambda: served_serial(name) == expected), docker("logs", name).stderr
    logs = docker("logs", name).stderr
    assert "reload requested" in logs
    assert "SSL configuration was not reloaded" not in logs
    assert started_at(name) == started  # same process, never restarted


def test_invalid_renewal_keeps_serving_previous_certificate(renewing_db, certs, tmp_path):
    name, volume = renewing_db
    before = served_serial(name)
    a, b = reissue(certs, tmp_path), reissue(certs, tmp_path)
    # Certificate from one issuance with the private key of another.
    (a / "mismatched.key").write_bytes((b / "db.key").read_bytes())
    fill_volume(
        volume, a, 999, {"tls.crt": "db.crt", "tls.key": "mismatched.key", "ca.crt": "ca.crt"}
    )
    assert wait_for(lambda: "SSL configuration was not reloaded" in docker("logs", name).stderr), (
        docker("logs", name).stderr
    )
    assert served_serial(name) == before
    assert docker("exec", name, "pg_isready", "-h", "127.0.0.1", check=False).returncode == 0


def test_invalid_reload_interval_is_refused(certs):
    volume = tls_volume(certs, 999, {"tls.crt": "db.crt", "tls.key": "db.key", "ca.crt": "ca.crt"})
    try:
        logs = run_init_expecting_failure(
            {
                "POSTGRES_PASSWORD": SUPER_PW,
                "ATHENA_APP_DB_PASSWORD": APP_PW,
                "ATHENA_TLS_RELOAD_INTERVAL": "soon",
            },
            volume,
        )
        assert "must be a positive integer" in logs
    finally:
        docker("volume", "rm", "-f", volume, check=False)
