#!/usr/bin/env bash
# End-to-end checks against a running local cluster:
#   1. the app answers over HTTPS on 127.0.0.1 (certificate verified against
#      the local CA) and reports the database and migrations ready
#   2. plain HTTP is not served
#   3. a pod labelled as a DB client can reach athena-db:5432; an unlabelled
#      pod in the same namespace cannot (NetworkPolicy)
#   4. every app connection to PostgreSQL uses TLS 1.3 with a client cert
#   5. Kubernetes Secrets are encrypted in etcd
#   6. nothing but 127.0.0.1:443 is published on the host
set -Eeuo pipefail

CLUSTER="${1:-athena}"
NAMESPACE="${2:-athena}"
BASE_URL="${BASE_URL:-https://127.0.0.1}"
CA_CERT="${CA_CERT:-infra/k8s/overlays/local/.secrets/tls/ca.crt}"
DB_IMAGE="${DB_IMAGE:-athena_db:0.1.0}"
CONTEXT="kind-${CLUSTER}"
KUBECTL=(kubectl --context "$CONTEXT" -n "$NAMESPACE")
failures=0

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*" >&2; failures=$((failures + 1)); }

expect_https() {
  local path="$1" expected="$2" body
  body="$(curl -fsS --max-time 5 --cacert "$CA_CERT" "${BASE_URL}${path}" 2>&1)" \
    || { fail "GET ${path}: ${body}"; return; }
  if grep -q -- "$expected" <<<"$body"; then pass "GET ${path} contains ${expected}"; else fail "GET ${path}: ${body}"; fi
}

# Run pg_isready from a short-lived, PodSecurity-"restricted" pod.
probe_db_from_pod() {
  local label_json="$1" name="db-probe-$RANDOM"
  "${KUBECTL[@]}" run "$name" --rm -i --quiet --restart=Never --image="$DB_IMAGE" \
    --image-pull-policy=IfNotPresent --pod-running-timeout=60s \
    --overrides="{\"metadata\":{\"labels\":${label_json}},\"spec\":{\"automountServiceAccountToken\":false,\"securityContext\":{\"runAsNonRoot\":true,\"runAsUser\":999,\"seccompProfile\":{\"type\":\"RuntimeDefault\"}},\"containers\":[{\"name\":\"probe\",\"image\":\"${DB_IMAGE}\",\"command\":[\"pg_isready\",\"-h\",\"athena-db\",\"-p\",\"5432\",\"-t\",\"5\"],\"securityContext\":{\"allowPrivilegeEscalation\":false,\"capabilities\":{\"drop\":[\"ALL\"]}}}]}}" \
    2>&1
}

# The labelled probe can lose a race on a fresh cluster: the DB pod may still
# be settling, the probe pod's image may still be loading, or the CNI may not
# have applied the NetworkPolicy allow rule to a brand-new pod yet. Retry for
# up to DB_PROBE_ATTEMPTS x DB_PROBE_DELAY seconds (default 6 x 5s) and show
# the last attempt's output if it never succeeds.
DB_PROBE_ATTEMPTS="${DB_PROBE_ATTEMPTS:-6}"
DB_PROBE_DELAY="${DB_PROBE_DELAY:-5}"
probe_db_with_retry() {
  local label_json="$1" attempt=1 output
  while :; do
    output="$(probe_db_from_pod "$label_json")" && return 0
    [ "$attempt" -ge "$DB_PROBE_ATTEMPTS" ] && break
    attempt=$((attempt + 1))
    sleep "$DB_PROBE_DELAY"
  done
  echo "db probe failed after ${DB_PROBE_ATTEMPTS} attempts; last output:" >&2
  echo "${output:-<none>}" >&2
  "${KUBECTL[@]}" get pods,networkpolicy -o wide >&2 || true
  return 1
}

db_sql() {
  "${KUBECTL[@]}" exec statefulset/athena-db -- psql -U postgres -d athena_db -tAc "$1"
}

# Wait (up to 60s) for the node port to route to ready endpoints; kube-proxy
# may lag a few seconds behind the rollout.
wait_for_app() {
  local tries=30
  while [ "$tries" -gt 0 ]; do
    curl -fsS --max-time 3 --cacert "$CA_CERT" "${BASE_URL}/healthz" >/dev/null 2>&1 && return 0
    tries=$((tries - 1))
    sleep 2
  done
  echo "app not reachable at ${BASE_URL}; last attempt:" >&2
  curl -v --max-time 5 --cacert "$CA_CERT" "${BASE_URL}/healthz" >&2 || true
  return 1
}

# 1-2. HTTPS only
wait_for_app || fail "app never became reachable at ${BASE_URL}"
expect_https /healthz '"status": "ok"'
expect_https /readyz '"migrations", "ok": true'
expect_https /api/v1/meta '"name":"Athena"'
expect_https / '<title>Athena</title>'
if curl -fsS --max-time 5 "http://127.0.0.1/healthz" >/dev/null 2>&1; then
  fail "plain HTTP is being served on 127.0.0.1:80"
else
  pass "plain HTTP is not served"
fi
if curl -fsS --max-time 5 --cacert "$CA_CERT" --tlsv1.0 --tls-max 1.1 "${BASE_URL}/healthz" >/dev/null 2>&1; then
  fail "legacy TLS (1.0/1.1) accepted"
else
  pass "legacy TLS (1.0/1.1) refused"
fi

# 3. network isolation
# The allowed path is checked first, with retries, so the blocked check below
# runs only once the DB is known to be accepting connections; a blocked
# result then means the NetworkPolicy, not a DB that wasn't up yet.
if probe_db_with_retry '{"athena.io/db-client":"true"}'; then
  pass "labelled client reaches athena-db:5432"
else
  fail "labelled client could not reach athena-db:5432"
fi
if probe_db_from_pod '{"app.kubernetes.io/name":"intruder"}' >/dev/null; then
  fail "unlabelled pod reached athena-db:5432 (NetworkPolicy not enforced?)"
else
  pass "unlabelled pod is blocked from athena-db:5432"
fi

# 4. database connections encrypted (warm a connection first)
curl -fsS --max-time 5 --cacert "$CA_CERT" "${BASE_URL}/readyz" >/dev/null || true
summary="$(db_sql "SELECT count(*) FILTER (WHERE s.ssl AND s.version = 'TLSv1.3' AND s.client_dn LIKE '%CN=athena_app%'), count(*) FILTER (WHERE NOT s.ssl) FROM pg_stat_activity a JOIN pg_stat_ssl s USING (pid) WHERE a.usename = 'athena_app'" 2>&1 || true)"
if [[ "$summary" =~ ^([1-9][0-9]*)\|0$ ]]; then
  pass "all ${BASH_REMATCH[1]} app DB connection(s) use TLS 1.3 with a client certificate"
else
  fail "app DB connections not all mutual TLS 1.3 (secure|plaintext = ${summary})"
fi

# 5. Secrets encrypted at rest in etcd
secret="$("${KUBECTL[@]}" get secrets -o name | sed -n 's|secret/\(athena-app-secrets-.*\)|\1|p' | head -n 1)"
raw="$(kubectl --context "$CONTEXT" -n kube-system exec "etcd-${CLUSTER}-control-plane" -- etcdctl \
  --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt \
  --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key \
  get "/registry/secrets/${NAMESPACE}/${secret}" --print-value-only 2>/dev/null | head -c 64 | tr -cd '[:print:]' || true)"
if [[ "$raw" == k8s:enc:secretbox:v1:* ]]; then
  pass "Secret ${secret} is encrypted in etcd (secretbox)"
else
  fail "Secret ${secret} is NOT encrypted in etcd (starts with: ${raw:0:24})"
fi

# 6. host exposure
published="$(docker port "${CLUSTER}-control-plane" | grep -v '6443/tcp' || true)"
if [ "$published" = "30443/tcp -> 127.0.0.1:443" ]; then
  pass "only 127.0.0.1:443 is published on the host"
else
  fail "unexpected host ports: ${published}"
fi

if [ "$failures" -gt 0 ]; then
  echo "${failures} check(s) failed" >&2
  exit 1
fi
echo "All smoke checks passed."
