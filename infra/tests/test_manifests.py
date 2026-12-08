"""Security and robustness invariants for the rendered Kubernetes manifests."""

import subprocess

import pytest
import yaml
from conftest import REPO_ROOT

WORKLOAD_KINDS = {"Deployment", "StatefulSet", "Job", "CronJob"}


def by_kind(docs, kind):
    return [d for d in docs if d["kind"] == kind]


def one(docs, kind, name):
    matches = [d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name]
    assert len(matches) == 1, f"expected one {kind}/{name}, found {len(matches)}"
    return matches[0]


def pod_template(doc):
    if doc["kind"] == "CronJob":
        return doc["spec"]["jobTemplate"]["spec"]["template"]
    return doc["spec"]["template"]


def pod_specs(docs):
    for doc in docs:
        if doc["kind"] in WORKLOAD_KINDS:
            yield doc, pod_template(doc)["spec"]


def containers(docs):
    for doc, spec in pod_specs(docs):
        for container in spec.get("containers", []) + spec.get("initContainers", []):
            yield doc, container


# --- Namespace -------------------------------------------------------------


def test_everything_is_namespaced_to_athena(local_manifests):
    for doc in local_manifests:
        if doc["kind"] != "Namespace":
            assert doc["metadata"].get("namespace") == "athena", doc["metadata"]["name"]


def test_namespace_enforces_restricted_pod_security(local_manifests):
    labels = one(local_manifests, "Namespace", "athena")["metadata"]["labels"]
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"


# --- Pod hardening ----------------------------------------------------------


def test_pods_run_as_non_root_with_seccomp(local_manifests):
    for doc, spec in pod_specs(local_manifests):
        ctx = spec["securityContext"]
        assert ctx["runAsNonRoot"] is True, doc["metadata"]["name"]
        assert ctx["runAsUser"] != 0
        assert ctx["seccompProfile"]["type"] == "RuntimeDefault"
        assert spec["automountServiceAccountToken"] is False
        assert spec.get("hostNetwork") is not True
        assert spec.get("hostPID") is not True


def test_containers_are_locked_down(local_manifests):
    for doc, c in containers(local_manifests):
        ctx = c["securityContext"]
        where = f"{doc['metadata']['name']}/{c['name']}"
        assert ctx["allowPrivilegeEscalation"] is False, where
        assert ctx["readOnlyRootFilesystem"] is True, where
        assert ctx["capabilities"]["drop"] == ["ALL"], where
        assert not ctx.get("privileged"), where


def test_containers_have_requests_and_limits(local_manifests):
    for doc, c in containers(local_manifests):
        res = c["resources"]
        for section in ("requests", "limits"):
            assert {"cpu", "memory"} <= set(res[section]), f"{doc['metadata']['name']} {section}"


def test_images_are_pinned(local_manifests):
    for _, c in containers(local_manifests):
        image = c["image"]
        assert ":" in image and not image.endswith(":latest"), image
        assert c["imagePullPolicy"] == "IfNotPresent"


def test_long_running_containers_have_probes(local_manifests):
    for doc, c in containers(local_manifests):
        if doc["kind"] in ("Job", "CronJob"):
            continue
        for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
            assert probe in c, f"{doc['metadata']['name']} lacks {probe}"


def test_app_liveness_does_not_depend_on_database(local_manifests):
    c = one(local_manifests, "Deployment", "athena-app")["spec"]["template"]["spec"]["containers"][
        0
    ]
    assert c["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert c["readinessProbe"]["httpGet"]["path"] == "/readyz"


def test_app_probes_and_ports_are_https_only(local_manifests):
    c = one(local_manifests, "Deployment", "athena-app")["spec"]["template"]["spec"]["containers"][
        0
    ]
    assert [p["name"] for p in c["ports"]] == ["https"]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert c[probe]["httpGet"]["scheme"] == "HTTPS"
    for svc in by_kind(local_manifests, "Service"):
        if svc["spec"]["selector"].get("app.kubernetes.io/name") == "athena-app":
            assert [(p["name"], p["port"]) for p in svc["spec"]["ports"]] == [("https", 443)]


# --- Database isolation -----------------------------------------------------


def test_database_services_are_cluster_internal(local_manifests):
    for svc in by_kind(local_manifests, "Service"):
        if svc["spec"]["selector"].get("app.kubernetes.io/name") == "athena-db":
            assert svc["spec"].get("type", "ClusterIP") == "ClusterIP"
            assert all("nodePort" not in p for p in svc["spec"]["ports"])


def test_only_the_app_is_exposed_outside_the_cluster(local_manifests):
    exposed = [
        s
        for s in by_kind(local_manifests, "Service")
        if s["spec"].get("type") in ("NodePort", "LoadBalancer")
    ]
    assert [s["metadata"]["name"] for s in exposed] == ["athena-app-nodeport"]
    assert exposed[0]["spec"]["selector"] == {"app.kubernetes.io/name": "athena-app"}
    assert exposed[0]["spec"]["ports"][0]["nodePort"] == 30443


def test_default_deny_policy_exists(local_manifests):
    policy = one(local_manifests, "NetworkPolicy", "default-deny-all")
    assert policy["spec"]["podSelector"] == {}
    assert set(policy["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in policy["spec"] and "egress" not in policy["spec"]


def test_db_accepts_only_labelled_clients_on_5432(local_manifests):
    spec = one(local_manifests, "NetworkPolicy", "athena-db")["spec"]
    assert spec["podSelector"]["matchLabels"] == {"app.kubernetes.io/name": "athena-db"}
    (rule,) = spec["ingress"]
    (source,) = rule["from"]
    assert source == {"podSelector": {"matchLabels": {"athena.io/db-client": "true"}}}
    assert rule["ports"] == [{"protocol": "TCP", "port": 5432}]
    assert spec["egress"] == []


def test_db_client_label_only_on_app_and_migrations(local_manifests):
    clients = {
        doc["metadata"]["name"]
        for doc, _ in pod_specs(local_manifests)
        if pod_template(doc)["metadata"]["labels"].get("athena.io/db-client") == "true"
    }
    assert clients == {"athena-app", "athena-migrate", "athena-backup"}


def test_app_accepts_only_https_port(local_manifests):
    spec = one(local_manifests, "NetworkPolicy", "athena-app")["spec"]
    assert spec["policyTypes"] == ["Ingress"]
    (rule,) = spec["ingress"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 8000}]


def test_db_clients_egress_limited_to_database(local_manifests):
    spec = one(local_manifests, "NetworkPolicy", "db-client-egress")["spec"]
    assert spec["podSelector"] == {"matchLabels": {"athena.io/db-client": "true"}}
    (rule,) = spec["egress"]
    assert rule["to"] == [{"podSelector": {"matchLabels": {"app.kubernetes.io/name": "athena-db"}}}]
    assert rule["ports"] == [{"protocol": "TCP", "port": 5432}]


def test_db_data_survives_statefulset_deletion(local_manifests):
    sts = one(local_manifests, "StatefulSet", "athena-db")
    assert sts["spec"]["persistentVolumeClaimRetentionPolicy"]["whenDeleted"] == "Retain"
    mounts = {
        m["name"]: m["mountPath"]
        for m in sts["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]
    }
    assert mounts["data"] == "/var/lib/postgresql"


# --- Secrets and configuration ---------------------------------------------


def test_base_contains_no_secrets(base_manifests):
    assert by_kind(base_manifests, "Secret") == []


def test_configmaps_hold_no_credentials(local_manifests):
    for cm in by_kind(local_manifests, "ConfigMap"):
        for key in cm.get("data", {}):
            assert not any(w in key.upper() for w in ("PASSWORD", "SECRET", "TOKEN")), key


def test_database_connection_requires_verified_mutual_tls(local_manifests):
    data = one(local_manifests, "ConfigMap", "athena-app-config")["data"]
    assert data["POSTGRES_SSLMODE"] == "verify-full"
    mounts = {}
    for doc, c in containers(local_manifests):
        if doc["metadata"]["name"] in ("athena-app", "athena-migrate"):
            mounts = {m["mountPath"] for m in c["volumeMounts"]}
            for key in ("POSTGRES_SSLROOTCERT", "POSTGRES_SSLCERT", "POSTGRES_SSLKEY"):
                assert data[key].rsplit("/", 1)[0] in mounts, (doc["metadata"]["name"], key)
    # cert-manager Secret keys
    assert data["POSTGRES_SSLCERT"].endswith("/tls.crt")
    assert data["POSTGRES_SSLKEY"].endswith("/tls.key")


def certificates(docs):
    return {d["spec"]["secretName"]: d for d in by_kind(docs, "Certificate")}


def test_certificates_are_issued_and_renewed_by_cert_manager(local_manifests):
    certs = certificates(local_manifests)
    assert set(certs) == {
        "athena-db-tls",
        "athena-app-https",
        "athena-app-db-tls",
        "athena-backup-db-tls",
    }
    for cert in certs.values():
        spec = cert["spec"]
        assert spec["issuerRef"] == {"kind": "Issuer", "name": "athena-ca"}
        assert spec["duration"] == "2160h" and spec["renewBefore"] == "720h"
        assert spec["privateKey"]["rotationPolicy"] == "Always"
        assert spec["privateKey"]["algorithm"] == "ECDSA"
    issuer = one(local_manifests, "Issuer", "athena-ca")
    assert issuer["spec"]["ca"]["secretName"] == "athena-ca"
    assert one(local_manifests, "Secret", "athena-ca")["type"] == "kubernetes.io/tls"


def test_certificate_identities_match_their_use(local_manifests):
    certs = certificates(local_manifests)
    # Client certificates: the CN is the PostgreSQL role (clientcert=verify-full).
    assert certs["athena-app-db-tls"]["spec"]["commonName"] == "athena_app"
    assert certs["athena-backup-db-tls"]["spec"]["commonName"] == "athena_backup"
    for name in ("athena-app-db-tls", "athena-backup-db-tls"):
        assert "client auth" in certs[name]["spec"]["usages"]
    db = certs["athena-db-tls"]["spec"]
    assert "server auth" in db["usages"]
    assert "athena-db" in db["dnsNames"]
    app = certs["athena-app-https"]["spec"]
    assert "127.0.0.1" in app["ipAddresses"]
    assert "server auth" in app["usages"]


def test_database_reloads_renewed_certificates(local_manifests):
    (c,) = one(local_manifests, "StatefulSet", "athena-db")["spec"]["template"]["spec"][
        "containers"
    ]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert int(env["ATHENA_TLS_RELOAD_INTERVAL"]) <= 60


def test_secret_volumes_are_not_world_readable(local_manifests):
    for doc, spec in pod_specs(local_manifests):
        for volume in spec.get("volumes", []):
            if "secret" in volume:
                mode = volume["secret"]["defaultMode"]
                assert mode & 0o007 == 0, (doc["metadata"]["name"], volume["name"], oct(mode))


def test_app_has_encryption_keys_in_secret(local_manifests):
    import base64

    secrets = {
        s["metadata"]["name"].rsplit("-", 1)[0]: s for s in by_kind(local_manifests, "Secret")
    }
    data = secrets["athena-app-secrets"]["data"]
    keys = base64.b64decode(data["ATHENA_FIELD_ENCRYPTION_KEYS"]).decode()
    assert len(keys) == 44 and keys.endswith("=")
    assert len(base64.b64decode(data["ATHENA_SEARCH_HMAC_KEY"])) >= 32


def test_every_secret_and_configmap_reference_resolves(local_manifests):
    secrets = {s["metadata"]["name"]: s for s in by_kind(local_manifests, "Secret")}
    for name in certificates(local_manifests):  # created by cert-manager
        secrets[name] = {"data": {"tls.crt": "", "tls.key": "", "ca.crt": ""}}
    configmaps = {c["metadata"]["name"] for c in by_kind(local_manifests, "ConfigMap")}
    for _doc, c in containers(local_manifests):
        for source in c.get("envFrom", []):
            if "secretRef" in source:
                assert source["secretRef"]["name"] in secrets
            if "configMapRef" in source:
                assert source["configMapRef"]["name"] in configmaps
        for var in c.get("env", []):
            ref = var.get("valueFrom", {}).get("secretKeyRef")
            if ref:
                assert ref["name"] in secrets, ref
                assert ref["key"] in secrets[ref["name"]]["data"], ref
    for _, spec in pod_specs(local_manifests):
        for volume in spec.get("volumes", []):
            if "secret" in volume:
                assert volume["secret"]["secretName"] in secrets, volume


def test_app_and_db_share_the_same_app_password(local_manifests):
    secrets = {
        s["metadata"]["name"].rsplit("-", 1)[0]: s["data"]
        for s in by_kind(local_manifests, "Secret")
    }
    assert (
        secrets["athena-app-secrets"]["POSTGRES_PASSWORD"]
        == secrets["athena-db-credentials"]["ATHENA_APP_DB_PASSWORD"]
    )
    assert (
        secrets["athena-db-credentials"]["POSTGRES_PASSWORD"]
        != secrets["athena-db-credentials"]["ATHENA_APP_DB_PASSWORD"]
    )


def test_no_secret_files_are_tracked_by_git():
    result = subprocess.run(  # noqa: S603, S607
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    tracked = result.stdout.splitlines()
    assert not [p for p in tracked if "/.secrets/" in p or p.endswith(".env")]


# --- Scalability -------------------------------------------------------------


def test_app_scales_horizontally(local_manifests):
    hpa = one(local_manifests, "HorizontalPodAutoscaler", "athena-app")["spec"]
    assert hpa["scaleTargetRef"] == {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "name": "athena-app",
    }
    assert hpa["minReplicas"] >= 2
    assert hpa["maxReplicas"] > hpa["minReplicas"]
    pdb = one(local_manifests, "PodDisruptionBudget", "athena-app")["spec"]
    assert pdb["minAvailable"] == 1


def test_deployment_leaves_replica_count_to_the_hpa(local_manifests):
    assert "replicas" not in one(local_manifests, "Deployment", "athena-app")["spec"]


def test_app_rollouts_are_zero_downtime(local_manifests):
    strategy = one(local_manifests, "Deployment", "athena-app")["spec"]["strategy"]
    assert strategy["rollingUpdate"]["maxUnavailable"] == 0


def test_app_service_is_stable_clusterip_for_load_balancers(local_manifests):
    svc = one(local_manifests, "Service", "athena-app")
    assert svc["spec"]["type"] == "ClusterIP"
    assert svc["spec"]["ports"][0]["port"] == 443


# --- Local cluster ---------------------------------------------------------------


def _kind_config():
    return yaml.safe_load((REPO_ROOT / "infra" / "kind" / "cluster.yaml").read_text())


def test_kind_publishes_only_https_on_loopback():
    mappings = [m for node in _kind_config()["nodes"] for m in node.get("extraPortMappings", [])]
    assert mappings == [
        {"containerPort": 30443, "hostPort": 443, "listenAddress": "127.0.0.1", "protocol": "TCP"}
    ]


def test_kind_encrypts_secrets_in_etcd():
    (node,) = _kind_config()["nodes"]
    patch = yaml.safe_load(node["kubeadmConfigPatches"][0])
    args = {a["name"]: a["value"] for a in patch["apiServer"]["extraArgs"]}
    path = args["encryption-provider-config"]
    (mount,) = node["extraMounts"]
    assert path.startswith(mount["containerPath"] + "/")
    assert mount["readOnly"] is True


def test_etcd_encryption_config_uses_secretbox(tmp_path):
    subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "gen-etcd-encryption.sh"), str(tmp_path)],
        check=True,
        capture_output=True,
    )
    config = yaml.safe_load((tmp_path / "encryption-config.yaml").read_text())
    (rule,) = config["resources"]
    assert rule["resources"] == ["secrets"]
    first = rule["providers"][0]
    assert "secretbox" in first
    import base64

    assert len(base64.b64decode(first["secretbox"]["keys"][0]["secret"])) == 32
    assert oct((tmp_path / "encryption-config.yaml").stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("path", ["components/gateway"])
def test_optional_components_are_valid_yaml(path):
    from conftest import K8S_DIR

    for file in (K8S_DIR / path).glob("*.yaml"):
        assert list(yaml.safe_load_all(file.read_text()))


# --- Backups ----------------------------------------------------------------------


def test_backup_runs_as_read_only_role_over_mutual_tls(local_manifests):
    cron = one(local_manifests, "CronJob", "athena-backup")
    assert cron["spec"]["concurrencyPolicy"] == "Forbid"
    (c,) = pod_template(cron)["spec"]["containers"]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["PGUSER"] == "athena_backup"
    assert env["PGSSLMODE"] == "verify-full"
    assert env["PGSSLCERT"] == "/etc/athena/db-tls/tls.crt"
    assert c["command"] == ["/usr/local/bin/athena-backup.sh"]


def test_cluster_holds_only_the_public_backup_key(local_manifests):
    names = {d["metadata"]["name"].rsplit("-", 1)[0]: d for d in local_manifests}
    recipients = names["athena-backup-recipients"]
    assert recipients["kind"] == "ConfigMap"
    assert recipients["data"]["recipients.txt"].startswith("age1")
    for doc in local_manifests:
        text = yaml.safe_dump(doc)
        assert "AGE-SECRET-KEY" not in text, doc["metadata"]["name"]


def test_backup_volume_is_mounted_read_write_only_by_backup_job(local_manifests):
    writers = set()
    for doc, spec in pod_specs(local_manifests):
        for volume in spec.get("volumes", []):
            if volume.get("persistentVolumeClaim", {}).get("claimName") == "athena-backups":
                writers.add(doc["metadata"]["name"])
    assert writers == {"athena-backup"}
