#!/usr/bin/env bash
# Prove that renewed certificates are picked up WITHOUT restarting anything:
#   1. record the serial numbers the app (HTTPS) and database (TLS) present,
#      and the pod UIDs and restart counts
#   2. renew every certificate (scripts/renew-certs.sh)
#   3. wait until both endpoints present the new serials
#   4. check no pod was replaced or restarted
#
#   scripts/verify-cert-rotation.sh [cluster] [namespace]
set -Eeuo pipefail

CLUSTER="${1:-athena}"
NAMESPACE="${2:-athena}"
KUBECTL=(kubectl --context "kind-${CLUSTER}" -n "$NAMESPACE")
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WAIT_SECONDS="${WAIT_SECONDS:-150}"

app_serial() {
  openssl s_client -connect 127.0.0.1:443 -servername localhost </dev/null 2>/dev/null \
    | openssl x509 -noout -serial 2>/dev/null | cut -d= -f2
}

db_serial() {
  "${KUBECTL[@]}" exec statefulset/athena-db -- sh -c \
    'openssl s_client -starttls postgres -connect 127.0.0.1:5432 </dev/null 2>/dev/null | openssl x509 -noout -serial' \
    2>/dev/null | cut -d= -f2
}

pod_state() {
  "${KUBECTL[@]}" get pods -l 'app.kubernetes.io/name in (athena-app,athena-db)' \
    -o jsonpath='{range .items[*]}{.metadata.uid}:{.status.containerStatuses[0].restartCount}{"\n"}{end}' | sort
}

wait_for_change() {
  local label="$1" getter="$2" old="$3" waited=0 current
  while :; do
    current="$($getter)"
    if [ -n "$current" ] && [ "$current" != "$old" ]; then
      echo "PASS  ${label} now presents renewed certificate (serial ${current})"
      return 0
    fi
    if [ "$waited" -ge "$WAIT_SECONDS" ]; then
      echo "FAIL  ${label} still presents serial ${current:-<none>} after ${WAIT_SECONDS}s" >&2
      return 1
    fi
    sleep 5
    waited=$((waited + 5))
  done
}

main() {
  local app_before db_before pods_before failures=0
  app_before="$(app_serial)"
  db_before="$(db_serial)"
  pods_before="$(pod_state)"
  [ -n "$app_before" ] || { echo "could not read the app certificate" >&2; exit 1; }
  [ -n "$db_before" ] || { echo "could not read the database certificate" >&2; exit 1; }
  echo "before: app serial ${app_before}, db serial ${db_before}"

  "$here/renew-certs.sh" "$CLUSTER" "$NAMESPACE"

  wait_for_change "app (https://127.0.0.1)" app_serial "$app_before" || failures=$((failures + 1))
  wait_for_change "database (athena-db:5432)" db_serial "$db_before" || failures=$((failures + 1))

  if [ "$(pod_state)" = "$pods_before" ]; then
    echo "PASS  no app or database pod was restarted or replaced"
  else
    echo "FAIL  pods changed during rotation:" >&2
    echo "before:" >&2; echo "$pods_before" >&2
    echo "after:" >&2; pod_state >&2
    failures=$((failures + 1))
  fi
  [ "$failures" -eq 0 ] || exit 1
  echo "Certificate rotation verified."
}

main "$@"
