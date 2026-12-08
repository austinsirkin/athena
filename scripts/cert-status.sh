#!/usr/bin/env bash
# Explain why cert-manager hasn't issued Athena's certificates: the Issuer's
# and each Certificate's status, a plain-English cause and next step, and
# cert-manager's own recent errors. Used by `make deploy` when the wait for
# certificates fails; safe to run by hand any time.
#
#   scripts/cert-status.sh [cluster] [namespace]

CLUSTER="${1:-${CLUSTER:-athena}}"
NAMESPACE="${2:-${NAMESPACE:-athena}}"
ISSUER="${ISSUER:-athena-ca}"
TLS_DIR="${TLS_DIR:-infra/k8s/overlays/local/.secrets/tls}"

k() { kubectl --context "kind-$CLUSTER" "$@"; }

issuer_status() {
  k -n "$NAMESPACE" get issuer "$ISSUER" \
    -o jsonpath='{range .status.conditions[?(@.type=="Ready")]}{.status}{"|"}{.reason}{"|"}{.message}{end}' 2>&1
}

certificate_lines() {
  k -n "$NAMESPACE" get certificate \
    -o jsonpath='{range .items[*]}{.metadata.name}{"|"}{range .status.conditions[?(@.type=="Ready")]}{.status}{"|"}{.reason}{"|"}{.message}{end}{"\n"}{end}' 2>/dev/null
}

cert_manager_errors() {
  k -n cert-manager logs deploy/cert-manager --tail=300 2>/dev/null |
    grep -iE 'error|fail' | tail -n 5 | cut -c1-400
}

cert_manager_running() {
  [[ "$(k -n cert-manager get deploy cert-manager cert-manager-webhook \
    -o jsonpath='{range .items[*]}{.status.availableReplicas}{" "}{end}' 2>/dev/null)" =~ ^[1-9][0-9]*\ [1-9] ]]
}

# explain ISSUER_STATUS: CAUSE and NEXT lines for the most likely problem.
explain() {
  local status="$1"
  case "$status" in
    *"duplicate extension"* | *"failed to parse"* | *"error decoding"* | *"x509:"*)
      echo "CAUSE: the local CA certificate ($TLS_DIR/ca.crt) is invalid, so cert-manager can't sign with it. An older version of scripts/gen-certs.sh made it that way on OpenSSL 1.1 (Ubuntu 20.04)."
      echo "NEXT:  git pull, then: kind delete cluster --name $CLUSTER && make up (make up replaces the broken CA automatically)."
      ;;
    *"not found"*)
      echo "CAUSE: the Secret holding the CA ($ISSUER) is missing from namespace $NAMESPACE."
      echo "NEXT:  make secrets deploy (it creates $TLS_DIR/ca.crt and the Secret)."
      ;;
    True\|*)
      echo "CAUSE: the Issuer is ready but certificates are still pending; cert-manager may be retrying after an earlier error (see its errors below)."
      echo "NEXT:  wait a minute and run 'make deploy' again; if it repeats, kind delete cluster --name $CLUSTER && make up."
      ;;
    "")
      if ! cert_manager_running; then
        echo "CAUSE: cert-manager itself isn't running, so nothing issues the certificates."
        echo "NEXT:  kubectl --context kind-$CLUSTER -n cert-manager get pods; then make cert-manager deploy."
      else
        echo "CAUSE: the Issuer $ISSUER has no status yet: cert-manager hasn't processed it."
        echo "NEXT:  check cert-manager's errors below; make cert-manager deploy."
      fi
      ;;
    *)
      echo "CAUSE: the Issuer $ISSUER is not ready: ${status##*|}"
      echo "NEXT:  fix what that message says, then make deploy."
      ;;
  esac
}

main() {
  local status line name ready reason message
  status="$(issuer_status)"
  echo "cert-manager didn't issue Athena's certificates."
  explain "$status"
  echo
  echo "Issuer $ISSUER: ${status:-no status}"
  echo "Certificates:"
  while IFS='|' read -r name ready reason message; do
    [[ -n "$name" ]] || continue
    printf '  %-26s %-6s %s\n' "$name" "${ready:-?}" "${reason:+$reason: }${message:-no status yet}"
  done < <(certificate_lines)
  line="$(cert_manager_errors)"
  if [[ -n "$line" ]]; then
    echo "cert-manager's recent errors:"
    printf '%s\n' "$line" | sed 's/^/  /'
  fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -uo pipefail
  main "$@"
fi
