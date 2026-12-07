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
set -Eeuo pipefail
umask 077

out_dir="${1:-infra/k8s/overlays/local/.secrets/tls}"
namespace="${2:-athena}"
CA_DAYS=3650
LEAF_DAYS=825

new_key() { openssl ecparam -name prime256v1 -genkey -noout -out "$1"; }

make_ca() {
  [ -s "$out_dir/ca.crt" ] && [ -s "$out_dir/ca.key" ] && { echo "keep     $out_dir/ca.crt"; return 0; }
  new_key "$out_dir/ca.key"
  openssl req -x509 -new -key "$out_dir/ca.key" -sha256 -days "$CA_DAYS" \
    -subj "/O=Athena/CN=Athena Local CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out "$out_dir/ca.crt"
  echo "created  $out_dir/ca.crt"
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
  openssl req -new -key "$out_dir/$name.key" -subj "/O=Athena/CN=$cn" -out "$out_dir/$name.csr"
  openssl x509 -req -in "$out_dir/$name.csr" -CA "$out_dir/ca.crt" -CAkey "$out_dir/ca.key" \
    -CAcreateserial -days "$LEAF_DAYS" -sha256 -extfile "$ext" -out "$out_dir/$name.crt" 2>/dev/null
  rm -f "$ext" "$out_dir/$name.csr"
  openssl verify -CAfile "$out_dir/ca.crt" "$out_dir/$name.crt" >/dev/null
  echo "created  $out_dir/$name.crt"
}

main() {
  command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"
  local svc="cluster.local"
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

main "$@"
