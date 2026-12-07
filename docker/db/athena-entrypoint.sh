#!/usr/bin/env bash
# Wrapper around the official entrypoint: install the TLS material that
# postgresql.conf points at, then hand over. PostgreSQL refuses a private key
# that others can read, and mounted secrets rarely have the right owner, so
# the key is copied to a private runtime directory owned by this user.
set -Eeuo pipefail

TLS_SOURCE_DIR="${ATHENA_DB_TLS_DIR:-/etc/athena/tls}"
TLS_RUNTIME_DIR="/var/run/postgresql/tls"

require_file() {
  if [ ! -s "$1" ]; then
    echo "athena_db: missing $1. TLS is mandatory; mount tls.crt, tls.key and ca.crt in ${TLS_SOURCE_DIR}." >&2
    exit 1
  fi
}

install_tls() {
  local name
  for name in tls.crt tls.key ca.crt; do
    require_file "${TLS_SOURCE_DIR}/${name}"
  done
  mkdir -p "$TLS_RUNTIME_DIR"
  chmod 700 "$TLS_RUNTIME_DIR"
  for name in tls.crt tls.key ca.crt; do
    cp "${TLS_SOURCE_DIR}/${name}" "${TLS_RUNTIME_DIR}/${name}"
  done
  chmod 600 "${TLS_RUNTIME_DIR}/tls.key"
  chmod 644 "${TLS_RUNTIME_DIR}/tls.crt" "${TLS_RUNTIME_DIR}/ca.crt"
}

# Only when starting the server; `docker run athena_db psql ...` etc. pass through.
if [ "${1:-}" = "postgres" ]; then
  install_tls
fi
exec docker-entrypoint.sh "$@"
