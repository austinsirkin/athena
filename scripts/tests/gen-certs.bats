#!/usr/bin/env bats
# Tests for scripts/gen-certs.sh with the openssl on this machine. CI also runs
# them on Ubuntu 20.04 (OpenSSL 1.1.1), where the CA used to get two
# basicConstraints extensions.
# shellcheck disable=SC2030,SC2031

bats_require_minimum_version 1.5.0

SCRIPT="$BATS_TEST_DIRNAME/../gen-certs.sh"
FIXTURE="$BATS_TEST_DIRNAME/fixtures/ca-duplicate-basic-constraints.crt"

setup() {
  TMP="$(mktemp -d)"
}

teardown() {
  rm -rf "$TMP"
}

extension_count() {
  openssl asn1parse -in "$1" | grep -c "$2" || true
}

@test "every certificate has each extension once ($(openssl version))" {
  run bash "$SCRIPT" "$TMP/tls"
  [ "$status" -eq 0 ]
  for c in ca db db-client db-backup app; do
    [ "$(extension_count "$TMP/tls/$c.crt" 'Basic Constraints')" -eq 1 ] || { echo "$c: basicConstraints repeated"; return 1; }
    [ "$(extension_count "$TMP/tls/$c.crt" 'Key Usage')" -ge 1 ]
  done
}

@test "the CA is a CA limited to signing, and leaves chain to it" {
  bash "$SCRIPT" "$TMP/tls" >/dev/null
  text="$(openssl x509 -in "$TMP/tls/ca.crt" -noout -text)"
  [[ "$text" == *"CA:TRUE, pathlen:0"* && "$text" == *"Certificate Sign, CRL Sign"* ]]
  for c in db db-client db-backup app; do
    openssl verify -CAfile "$TMP/tls/ca.crt" "$TMP/tls/$c.crt"
    [[ "$(openssl x509 -in "$TMP/tls/$c.crt" -noout -text)" == *"CA:FALSE"* ]]
  done
}

@test "subjects and names are right" {
  bash "$SCRIPT" "$TMP/tls" >/dev/null
  # OpenSSL versions differ in spacing ("CN = x" or "CN=x"); RFC 2253 doesn't.
  [[ "$(openssl x509 -in "$TMP/tls/db-client.crt" -noout -subject -nameopt RFC2253)" == *"CN=athena_app,"* ]]
  [[ "$(openssl x509 -in "$TMP/tls/db-backup.crt" -noout -subject -nameopt RFC2253)" == *"CN=athena_backup,"* ]]
  [[ "$(openssl x509 -in "$TMP/tls/app.crt" -noout -text)" == *"IP Address:127.0.0.1"* ]]
  [[ "$(openssl x509 -in "$TMP/tls/db.crt" -noout -text)" == *"DNS:athena-db.athena.svc.cluster.local"* ]]
}

@test "CA_ONLY=1 makes just the CA, private files are owner-only, reruns keep them" {
  CA_ONLY=1 bash "$SCRIPT" "$TMP/tls" >/dev/null
  [ -s "$TMP/tls/ca.crt" ] && [ ! -e "$TMP/tls/db.crt" ]
  [ "$(stat -c %a "$TMP/tls/ca.key" 2>/dev/null || stat -f %Lp "$TMP/tls/ca.key")" = 600 ]
  before="$(openssl x509 -in "$TMP/tls/ca.crt" -noout -fingerprint)"
  run bash "$SCRIPT" "$TMP/tls"
  [[ "$output" == *"keep     $TMP/tls/ca.crt"* ]]
  [ "$(openssl x509 -in "$TMP/tls/ca.crt" -noout -fingerprint)" = "$before" ]
}

@test "a certificate with a repeated extension is refused and removed" {
  # shellcheck source=../gen-certs.sh
  source "$SCRIPT"
  cp "$FIXTURE" "$TMP/bad.crt"
  [ "$(extension_count "$TMP/bad.crt" 'Basic Constraints')" -eq 2 ]
  run check_unique_extensions "$TMP/bad.crt"
  [ "$status" -eq 1 ]
  [[ "$output" == *"repeats extension(s): X509v3 Basic Constraints"* ]]
  [ ! -e "$TMP/bad.crt" ]
}

@test "a broken CA from an older version is replaced, with the certificates it signed" {
  mkdir -p "$TMP/tls"
  cp "$FIXTURE" "$TMP/tls/ca.crt"
  echo old-key >"$TMP/tls/ca.key"
  echo old-leaf >"$TMP/tls/db.crt"
  run bash "$SCRIPT" "$TMP/tls"
  [ "$status" -eq 0 ]
  [[ "$output" == *"replace  $TMP/tls/ca.crt"* ]]
  [ "$(extension_count "$TMP/tls/ca.crt" 'Basic Constraints')" -eq 1 ]
  openssl verify -CAfile "$TMP/tls/ca.crt" "$TMP/tls/db.crt"
}

@test "a good CA is kept" {
  CA_ONLY=1 bash "$SCRIPT" "$TMP/tls" >/dev/null
  run bash "$SCRIPT" "$TMP/tls"
  [[ "$output" != *"replace"* ]]
}
