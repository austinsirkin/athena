#!/usr/bin/env bats
# Tests for scripts/cert-status.sh, with kubectl replaced by a stub.
# shellcheck disable=SC2016,SC2030,SC2031

bats_require_minimum_version 1.5.0

SCRIPT="$BATS_TEST_DIRNAME/../cert-status.sh"

setup() {
  TMP="$(mktemp -d)"
  mkdir -p "$TMP/stub"
  PATH="$TMP/stub:$PATH"
  export ISSUER_STATUS="" CERTS="" CM_LOG="" CM_READY="1 1 "
  cat >"$TMP/stub/kubectl" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  *"get issuer"*) printf '%s' "$ISSUER_STATUS" ;;
  *"get certificate"*) printf '%b' "$CERTS" ;;
  *"logs deploy/cert-manager"*) printf '%b\n' "$CM_LOG" ;;
  *"get deploy cert-manager"*) printf '%s' "$CM_READY" ;;
esac
STUB
  chmod +x "$TMP/stub/kubectl"
}

teardown() {
  rm -rf "$TMP"
}

@test "a CA with a duplicate extension is named as the cause, with the fix" {
  ISSUER_STATUS='False|ErrInvalidKeyPair|Error decoding certificate PEM block: x509: certificate contains duplicate extension with OID "2.5.29.19"'
  CERTS='athena-app-https|False|Issuing|Issuing certificate as Secret does not exist\nathena-db-server|False|Issuing|Issuing certificate as Secret does not exist\n'
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ "$output" == *"CAUSE: the local CA certificate"*"is invalid"* ]]
  [[ "$output" == *"kind delete cluster --name athena && make up"* ]]
  [[ "$output" == *"athena-app-https"*"Issuing certificate as Secret does not exist"* ]]
  [[ "$output" == *"duplicate extension"* ]]
}

@test "a missing CA Secret says to run make secrets" {
  ISSUER_STATUS='False|ErrGetKeyPair|Error getting keypair for CA issuer: secret "athena-ca" not found'
  run bash "$SCRIPT"
  [[ "$output" == *"Secret holding the CA"*"is missing"* && "$output" == *"make secrets deploy"* ]]
}

@test "cert-manager not running is named" {
  CM_READY="0 1 "
  run bash "$SCRIPT"
  [[ "$output" == *"cert-manager itself isn't running"* ]]
}

@test "an issuer without status while cert-manager runs" {
  run bash "$SCRIPT"
  [[ "$output" == *"has no status yet"* ]]
}

@test "a ready issuer with pending certificates shows cert-manager's errors" {
  ISSUER_STATUS='True|KeyPairVerified|Signing CA verified'
  CERTS='athena-db-server|False|Pending|waiting\n'
  CM_LOG='I1208 fine\nE1208 controller.go:42] "re-queuing item due to error processing" err="boom"'
  run bash "$SCRIPT"
  [[ "$output" == *"Issuer is ready but certificates are still pending"* ]]
  [[ "$output" == *"re-queuing item due to error processing"* && "$output" != *"I1208 fine"* ]]
}

@test "any other issuer message is shown as the cause" {
  ISSUER_STATUS='False|Weird|something unexpected happened'
  run bash "$SCRIPT"
  [[ "$output" == *"is not ready: something unexpected happened"* ]]
}

@test "uses the given cluster and namespace" {
  cat >"$TMP/stub/kubectl" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$CALLS"
STUB
  export CALLS="$TMP/calls"
  run bash "$SCRIPT" other ns2
  grep -q -- "--context kind-other -n ns2 get issuer athena-ca" "$CALLS"
}
