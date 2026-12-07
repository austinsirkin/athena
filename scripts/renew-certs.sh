#!/usr/bin/env bash
# Renew every cert-manager Certificate in the namespace now, and wait for the
# new certificates to be issued. Normally unnecessary: cert-manager renews
# automatically 30 days before expiry. This does what `cmctl renew` does
# (sets the Issuing condition), so no extra tool is needed.
#
#   scripts/renew-certs.sh [cluster] [namespace]
set -Eeuo pipefail

CLUSTER="${1:-athena}"
NAMESPACE="${2:-athena}"
KUBECTL=(kubectl --context "kind-${CLUSTER}" -n "$NAMESPACE")
TIMEOUT_SECONDS="${TIMEOUT_SECONDS:-180}"

revision() {
  "${KUBECTL[@]}" get certificate "$1" -o jsonpath='{.status.revision}'
}

trigger() {
  local now
  now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  "${KUBECTL[@]}" patch certificate "$1" --subresource=status --type=json -p \
    "[{\"op\":\"add\",\"path\":\"/status/conditions/-\",\"value\":{\"type\":\"Issuing\",\"status\":\"True\",\"reason\":\"ManuallyTriggered\",\"message\":\"Renewal requested by scripts/renew-certs.sh\",\"lastTransitionTime\":\"${now}\"}}]" \
    >/dev/null
}

wait_for_revision() {
  local name="$1" previous="$2" waited=0
  until [ "$(revision "$name")" -gt "$previous" ] 2>/dev/null; do
    if [ "$waited" -ge "$TIMEOUT_SECONDS" ]; then
      echo "renew: ${name} was not reissued within ${TIMEOUT_SECONDS}s" >&2
      return 1
    fi
    sleep 2
    waited=$((waited + 2))
  done
  "${KUBECTL[@]}" wait --for=condition=Ready "certificate/${name}" --timeout=60s >/dev/null
}

main() {
  local names name failures=0
  declare -A before
  names="$("${KUBECTL[@]}" get certificates -o jsonpath='{.items[*].metadata.name}')"
  [ -n "$names" ] || { echo "renew: no certificates in namespace ${NAMESPACE}" >&2; exit 1; }
  for name in $names; do
    before[$name]="$(revision "$name")"
    trigger "$name"
  done
  for name in $names; do
    if wait_for_revision "$name" "${before[$name]:-0}"; then
      echo "renew: ${name} reissued (revision $(revision "$name"))"
    else
      failures=$((failures + 1))
    fi
  done
  [ "$failures" -eq 0 ] || exit 1
}

main "$@"
