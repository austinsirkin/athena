#!/usr/bin/env bash
# Create a private certificate authority and the TLS certificates Athena uses:
#
#   ca.crt / ca.key            local CA (trust ca.crt in your browser/OS)
#   db.crt / db.key            PostgreSQL server (athena-db)
#   db-client.crt / .key       app's client certificate for the DB (CN=athena_app)
#   db-backup.crt / .key       backup job's client certificate (CN=athena_backup)
#   app.crt / app.key          HTTPS for the app (127.0.0.1, localhost, athena-app)
#
#   scripts/gen-certs.sh [output_dir] [namespace]
#
# Existing files are kept. Keys are ECDSA P-256; everything is mode 600.
# CA_ONLY=1 creates just the CA: in the cluster, cert-manager issues and
# renews the other certificates from it.

out_dir="${1:-infra/k8s/overlays/local/.secrets/tls}"
namespace="${2:-athena}"
CA_DAYS=3650
LEAF_DAYS=825

new_key() { openssl ecparam -name prime256v1 -genkey -noout -out "$1"; }

# A self-contained OpenSSL config, so the system openssl.cnf can't add its own
# extensions: OpenSSL 1.1.x (Ubuntu 20.04) applies the default v3_ca section
# and -addext on top of it, giving the CA two basicConstraints extensions,
# which Go (kubectl, cert-manager) rejects as invalid.
# req_config <common_name> [extensions_section_body]
req_config() {
  local cn="$1" exts="${2:-}"
  printf '[req]\ndistinguished_name = dn\nprompt = no\n'
  [ -n "$exts" ] && printf 'x509_extensions = exts\n'
  printf '[dn]\nO = Athena\nCN = %s\n' "$cn"
  [ -n "$exts" ] && printf '[exts]\n%s\n' "$exts"
  return 0
}

make_ca() {
  local cnf
  [ -s "$out_dir/ca.crt" ] && [ -s "$out_dir/ca.key" ] && { echo "keep     $out_dir/ca.crt"; return 0; }
  new_key "$out_dir/ca.key"
  cnf="$(mktemp)"
  req_config "Athena Local CA" "basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash" > "$cnf"
  openssl req -config "$cnf" -x509 -new -key "$out_dir/ca.key" -sha256 -days "$CA_DAYS" \
    -out "$out_dir/ca.crt"
  rm -f "$cnf"
  check_unique_extensions "$out_dir/ca.crt"
  echo "created  $out_dir/ca.crt"
}

# Print the extensions a certificate repeats; true if there are any.
repeated_extensions() {
  local dupes
  dupes="$(openssl asn1parse -in "$1" | awk -F: '/OBJECT/ {print $NF}' |
    grep -E 'X509v3|Authority|Subject Key|Key Usage|Alternative' | sort | uniq -d)"
  [ -n "$dupes" ] && echo "$dupes"
}

# Fail if a certificate repeats an extension (Go refuses such certificates).
check_unique_extensions() {
  local dupes
  if dupes="$(repeated_extensions "$1")"; then
    echo "gen-certs: $1 repeats extension(s): $dupes ($(openssl version))" >&2
    rm -f "$1"
    exit 1
  fi
}

# A CA made by an earlier version of this script on OpenSSL 1.1.x repeats
# basicConstraints; Kubernetes and cert-manager reject it. Replace it, and the
# certificates it signed, rather than keep it.
replace_broken_ca() {
  [ -s "$out_dir/ca.crt" ] || return 0
  repeated_extensions "$out_dir/ca.crt" >/dev/null || return 0
  echo "replace  $out_dir/ca.crt (it repeats an extension, which Kubernetes rejects; made by an older version of this script)"
  rm -f "$out_dir"/*.crt "$out_dir"/*.key "$out_dir"/*.srl
}

# make_leaf <name> <common_name> <extendedKeyUsage> [subjectAltName]
make_leaf() {
  local name="$1" cn="$2" eku="$3" san="${4:-}" ext
  [ -s "$out_dir/$name.crt" ] && [ -s "$out_dir/$name.key" ] && { echo "keep     $out_dir/$name.crt"; return 0; }
  new_key "$out_dir/$name.key"
  ext="$(mktemp)"
  {
    echo "basicConstraints=critical,CA:FALSE"
    echo "keyUsage=critical,digitalSignature,keyEncipherment"
    echo "extendedKeyUsage=$eku"
    [ -n "$san" ] && echo "subjectAltName=$san"
  } > "$ext"
  req_config "$cn" > "$ext.req"
  openssl req -config "$ext.req" -new -key "$out_dir/$name.key" -out "$out_dir/$name.csr"
  openssl x509 -req -in "$out_dir/$name.csr" -CA "$out_dir/ca.crt" -CAkey "$out_dir/ca.key" \
    -CAcreateserial -days "$LEAF_DAYS" -sha256 -extfile "$ext" -out "$out_dir/$name.crt" 2>/dev/null
  rm -f "$ext" "$ext.req" "$out_dir/$name.csr"
  openssl verify -CAfile "$out_dir/ca.crt" "$out_dir/$name.crt" >/dev/null
  check_unique_extensions "$out_dir/$name.crt"
  echo "created  $out_dir/$name.crt"
}

main() {
  command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"
  local svc="cluster.local"
  replace_broken_ca
  make_ca
  if [ "${CA_ONLY:-0}" = "1" ]; then
    chmod 600 "$out_dir"/*
    return 0
  fi
  make_leaf db athena-db serverAuth \
    "DNS:athena-db,DNS:athena-db.${namespace},DNS:athena-db.${namespace}.svc,DNS:athena-db.${namespace}.svc.${svc},DNS:*.athena-db-headless.${namespace}.svc.${svc},DNS:localhost,IP:127.0.0.1"
  make_leaf db-client athena_app clientAuth
  make_leaf db-backup athena_backup clientAuth
  make_leaf app athena-app serverAuth \
    "DNS:localhost,IP:127.0.0.1,DNS:athena-app,DNS:athena-app.${namespace}.svc,DNS:athena-app.${namespace}.svc.${svc}"
  chmod 600 "$out_dir"/*
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -Eeuo pipefail
  umask 077
  main "$@"
fi
