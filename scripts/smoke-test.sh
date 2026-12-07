#!/usr/bin/env bash
# End-to-end checks against a running local cluster:
#   1. the app answers on http://127.0.0.1 and reports the database ready
#   2. a pod labelled as a DB client can reach athena-db:5432
#   3. an unlabelled pod in the same namespace cannot (NetworkPolicy)
#   4. nothing but the app port is published on the host
set -Eeuo pipefail

CLUSTER="${1:-athena}"
NAMESPACE="${2:-athena}"
BASE_URL="${BASE_URL:-http://127.0.0.1}"
DB_IMAGE="${DB_IMAGE:-athena_db:0.1.0}"
KUBECTL=(kubectl --context "kind-${CLUSTER}" -n "$NAMESPACE")
failures=0

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*" >&2; failures=$((failures + 1)); }

expect_http() {
  local path="$1" expected="$2" body
  body="$(curl -fsS --max-time 5 "${BASE_URL}${path}" 2>&1)" || { fail "GET ${path}: ${body}"; return; }
  if grep -q -- "$expected" <<<"$body"; then pass "GET ${path} contains ${expected}"; else fail "GET ${path}: ${body}"; fi
}

# Run pg_isready from a short-lived, PodSecurity-"restricted" pod.
probe_db_from_pod() {
  local label_json="$1" name="db-probe-$RANDOM"
  "${KUBECTL[@]}" run "$name" --rm -i --quiet --restart=Never --image="$DB_IMAGE" \
    --image-pull-policy=IfNotPresent --pod-running-timeout=60s \
    --overrides="{\"metadata\":{\"labels\":${label_json}},\"spec\":{\"automountServiceAccountToken\":false,\"securityContext\":{\"runAsNonRoot\":true,\"runAsUser\":999,\"seccompProfile\":{\"type\":\"RuntimeDefault\"}},\"containers\":[{\"name\":\"probe\",\"image\":\"${DB_IMAGE}\",\"command\":[\"pg_isready\",\"-h\",\"athena-db\",\"-p\",\"5432\",\"-t\",\"5\"],\"securityContext\":{\"allowPrivilegeEscalation\":false,\"capabilities\":{\"drop\":[\"ALL\"]}}}]}}" \
    >/dev/null 2>&1
}

expect_http /healthz '"status": "ok"'
expect_http /readyz '"migrations", "ok": true'
expect_http /api/v1/meta '"name":"Athena"'
expect_http / '<title>Athena</title>'

if probe_db_from_pod '{"athena.io/db-client":"true"}'; then
  pass "labelled client reaches athena-db:5432"
else
  fail "labelled client could not reach athena-db:5432"
fi

if probe_db_from_pod '{"app.kubernetes.io/name":"intruder"}'; then
  fail "unlabelled pod reached athena-db:5432 (NetworkPolicy not enforced?)"
else
  pass "unlabelled pod is blocked from athena-db:5432"
fi

published="$(docker port "${CLUSTER}-control-plane" | grep -v '6443/tcp' || true)"
if [ "$published" = "30080/tcp -> 127.0.0.1:80" ]; then
  pass "only 127.0.0.1:80 is published on the host"
else
  fail "unexpected host ports: ${published}"
fi

if [ "$failures" -gt 0 ]; then
  echo "${failures} check(s) failed" >&2
  exit 1
fi
echo "All smoke checks passed."
