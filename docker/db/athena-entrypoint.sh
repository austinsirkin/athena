#!/usr/bin/env bash
# Wrapper around the official entrypoint: install the TLS material that
# postgresql.conf points at, keep it current, then hand over. PostgreSQL
# refuses a private key that others can read, and mounted secrets rarely have
# the right owner, so files are copied to a private runtime directory owned by
# this user.
set -Eeuo pipefail

TLS_SOURCE_DIR="${ATHENA_DB_TLS_DIR:-/etc/athena/tls}"
TLS_RUNTIME_DIR="/var/run/postgresql/tls"
TLS_FILES=(tls.crt tls.key ca.crt)

# Returns non-zero (never exits) so the renewal watcher survives a transient
# problem with the mounted files.
install_tls() {
  local name
  for name in "${TLS_FILES[@]}"; do
    if [ ! -s "${TLS_SOURCE_DIR}/${name}" ]; then
      echo "athena_db: missing ${TLS_SOURCE_DIR}/${name}. TLS is mandatory; mount tls.crt, tls.key and ca.crt in ${TLS_SOURCE_DIR}." >&2
      return 1
    fi
  done
  mkdir -p "$TLS_RUNTIME_DIR" && chmod 700 "$TLS_RUNTIME_DIR" || return 1
  for name in "${TLS_FILES[@]}"; do
    # Copy then rename, so PostgreSQL never reads a half-written file.
    cp "${TLS_SOURCE_DIR}/${name}" "${TLS_RUNTIME_DIR}/.${name}.new" || return 1
  done
  chmod 600 "${TLS_RUNTIME_DIR}/.tls.key.new" || return 1
  chmod 644 "${TLS_RUNTIME_DIR}/.tls.crt.new" "${TLS_RUNTIME_DIR}/.ca.crt.new" || return 1
  for name in "${TLS_FILES[@]}"; do
    mv -f "${TLS_RUNTIME_DIR}/.${name}.new" "${TLS_RUNTIME_DIR}/${name}" || return 1
  done
}

tls_fingerprint() {
  # Changes when the content of any of the files changes.
  (cd "$1" && sha256sum "${TLS_FILES[@]}" 2>/dev/null) || true
}

# Renewed certificates (cert-manager rewrites the mounted Secret) are copied
# in and PostgreSQL is told to reload: new connections use the new
# certificate, existing ones are not interrupted, and nothing restarts.
# If a renewed pair is invalid, PostgreSQL logs it and keeps the old one.
watch_tls() {
  local interval="$1"
  while sleep "$interval"; do
    if [ "$(tls_fingerprint "$TLS_SOURCE_DIR")" != "$(tls_fingerprint "$TLS_RUNTIME_DIR")" ]; then
      if install_tls && pg_ctl status -D "$PGDATA" >/dev/null 2>&1; then
        pg_ctl reload -D "$PGDATA" >/dev/null && echo "athena_db: renewed TLS certificate installed; reload requested" >&2
      fi
    fi
  done
}

# Only when starting the server; `docker run athena_db psql ...` etc. pass through.
if [ "${1:-}" = "postgres" ]; then
  interval="${ATHENA_TLS_RELOAD_INTERVAL:-60}"
  if ! [[ "$interval" =~ ^[1-9][0-9]*$ ]]; then
    echo "athena_db: ATHENA_TLS_RELOAD_INTERVAL must be a positive integer" >&2
    exit 1
  fi
  install_tls || exit 1
  watch_tls "$interval" &
fi
exec docker-entrypoint.sh "$@"
