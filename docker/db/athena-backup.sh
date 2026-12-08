#!/usr/bin/env bash
# Encrypted logical backup of athena_db.
#
# pg_dump (custom format) is piped straight into age, so no plaintext ever
# touches disk. Backups are encrypted to public "recipient" keys only; the
# private key needed to decrypt is kept off the cluster.
#
# Environment:
#   PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD   connection (libpq)
#   PGSSLMODE, PGSSLROOTCERT, PGSSLCERT, PGSSLKEY      TLS (libpq)
#   BACKUP_DIR                 where to write (default /backups)
#   BACKUP_RECIPIENTS_FILE     age recipients, one per line (required)
#   BACKUP_RETENTION_COUNT     how many backups to keep (default 14)
set -Eeuo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-/backups}"
BACKUP_RECIPIENTS_FILE="${BACKUP_RECIPIENTS_FILE:-/etc/athena/backup/recipients.txt}"
BACKUP_RETENTION_COUNT="${BACKUP_RETENTION_COUNT:-14}"
PREFIX="athena_db"

log() { printf '%s athena-backup: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

check_config() {
  [ -n "${PGHOST:-}" ] || die "PGHOST is not set"
  [ -n "${PGDATABASE:-}" ] || die "PGDATABASE is not set"
  [ -n "${PGUSER:-}" ] || die "PGUSER is not set"
  [ -d "$BACKUP_DIR" ] && [ -w "$BACKUP_DIR" ] || die "$BACKUP_DIR is not a writable directory"
  [ -s "$BACKUP_RECIPIENTS_FILE" ] || die "recipients file $BACKUP_RECIPIENTS_FILE is missing or empty"
  grep -qE '^age1[0-9a-z]+$' "$BACKUP_RECIPIENTS_FILE" \
    || die "recipients file has no valid age public key (age1...)"
  [[ "$BACKUP_RETENTION_COUNT" =~ ^[1-9][0-9]*$ ]] || die "BACKUP_RETENTION_COUNT must be a positive integer"
}

# Write the encrypted dump to <name>.partial, then rename: a reader never sees
# a half-written backup, and a failure leaves nothing behind.
create_backup() {
  local name="$1" partial="$1.partial"
  trap 'rm -f "$partial"' ERR
  # Extensions are installed by the image's bootstrap, not restored by the app role.
  pg_dump --format=custom --compress=6 --no-owner --no-privileges --exclude-extension='*' \
    | age --encrypt --recipients-file "$BACKUP_RECIPIENTS_FILE" --output "$partial"
  [ -s "$partial" ] || { rm -f "$partial"; die "backup output is empty"; }
  (cd "$(dirname "$name")" && sha256sum "$(basename "$partial")" \
    | sed 's/\.partial$//' > "$(basename "$name").sha256")
  mv "$partial" "$name"
  trap - ERR
}

prune_backups() {
  local keep="$1" old
  # Newest first by name (names embed a UTC timestamp).
  find "$BACKUP_DIR" -maxdepth 1 -name "${PREFIX}-*.dump.age" -printf '%f\n' \
    | sort -r | tail -n +"$((keep + 1))" \
    | while read -r old; do
        rm -f "$BACKUP_DIR/$old" "$BACKUP_DIR/$old.sha256"
        log "pruned $old"
      done
  # Leftovers from interrupted runs.
  find "$BACKUP_DIR" -maxdepth 1 -name '*.partial' -mmin +60 -delete
}

main() {
  check_config
  local stamp name
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  name="$BACKUP_DIR/${PREFIX}-${stamp}.dump.age"
  log "starting backup of ${PGDATABASE}@${PGHOST} to $(basename "$name")"
  create_backup "$name"
  prune_backups "$BACKUP_RETENTION_COUNT"
  log "done: $(basename "$name") ($(stat -c %s "$name") bytes, encrypted)"
}

main "$@"
