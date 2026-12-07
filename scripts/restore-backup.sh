#!/usr/bin/env bash
# Restore athena_db from an encrypted backup in the cluster's backup volume.
#
#   CONFIRM=yes scripts/restore-backup.sh <backup-file|latest> [identity-file]
#
# The encrypted file is streamed out of the cluster, decrypted on THIS machine
# with the private key (which never enters the cluster), and streamed into
# pg_restore inside the database pod. Plaintext only ever exists in pipes.
# The app is scaled to zero during the restore and brought back afterwards.
# Destructive: existing objects are dropped and recreated from the backup.
set -Eeuo pipefail

CLUSTER="${CLUSTER:-athena}"
NAMESPACE="${NAMESPACE:-athena}"
DB_IMAGE="${DB_IMAGE:-athena_db:0.1.0}"
KUBECTL=(kubectl --context "kind-${CLUSTER}" -n "$NAMESPACE")
backup="${1:?usage: CONFIRM=yes $0 <backup-file|latest> [identity-file]}"
identity="${2:-infra/k8s/overlays/local/.secrets/backup/identity.txt}"
reader="athena-backup-reader-$RANDOM"
app_replicas=""

log() { echo "restore: $*" >&2; }
die() { log "ERROR: $*"; exit 1; }

cleanup() {
  "${KUBECTL[@]}" delete pod "$reader" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  if [ -n "$app_replicas" ]; then
    log "scaling athena-app back to ${app_replicas}"
    "${KUBECTL[@]}" scale deployment/athena-app --replicas="$app_replicas" >/dev/null || true
  fi
}
trap cleanup EXIT

identity_abs() {
  echo "$(cd "$(dirname "$identity")" && pwd)/$(basename "$identity")"
}

decrypt() {
  if command -v age >/dev/null 2>&1; then
    age --decrypt --identity "$identity"
  else
    docker run --rm -i --user "$(id -u):$(id -g)" -v "$(identity_abs):/identity:ro" \
      --entrypoint age "$DB_IMAGE" --decrypt --identity /identity
  fi
}

reader_overrides() {
  cat <<JSON
{"spec":{"automountServiceAccountToken":false,
 "securityContext":{"runAsNonRoot":true,"runAsUser":999,"fsGroup":999,"seccompProfile":{"type":"RuntimeDefault"}},
 "containers":[{"name":"reader","image":"${DB_IMAGE}","command":["sleep","3600"],
   "securityContext":{"allowPrivilegeEscalation":false,"readOnlyRootFilesystem":true,"capabilities":{"drop":["ALL"]}},
   "volumeMounts":[{"name":"backups","mountPath":"/backups","readOnly":true}]}],
 "volumes":[{"name":"backups","persistentVolumeClaim":{"claimName":"athena-backups","readOnly":true}}]}}
JSON
}

start_reader() {
  # A minimal pod that only mounts the backup volume, read-only.
  "${KUBECTL[@]}" run "$reader" --restart=Never --image="$DB_IMAGE" \
    --image-pull-policy=IfNotPresent --overrides="$(reader_overrides)" >/dev/null
  "${KUBECTL[@]}" wait --for=condition=Ready "pod/$reader" --timeout=120s >/dev/null
}

resolve_backup() {
  if [ "$backup" = "latest" ]; then
    backup="$("${KUBECTL[@]}" exec "$reader" -- sh -c 'ls -1 /backups/athena_db-*.dump.age 2>/dev/null | sort | tail -n 1')"
    [ -n "$backup" ] || die "no backups found in the backup volume"
    backup="$(basename "$backup")"
  fi
  [[ "$backup" =~ ^athena_db-[0-9TZ]+\.dump\.age$ ]] || die "invalid backup name: $backup"
}

main() {
  [ "${CONFIRM:-}" = "yes" ] || die "this replaces the contents of athena_db; re-run with CONFIRM=yes"
  [ -s "$identity" ] || die "private key $identity not found"
  start_reader
  resolve_backup
  log "verifying checksum of $backup"
  "${KUBECTL[@]}" exec "$reader" -- sh -c "cd /backups && sha256sum -c '$backup.sha256'" >/dev/null \
    || die "checksum mismatch or missing for $backup"

  app_replicas="$("${KUBECTL[@]}" get deployment/athena-app -o jsonpath='{.spec.replicas}')"
  log "scaling athena-app to 0 (was ${app_replicas})"
  "${KUBECTL[@]}" scale deployment/athena-app --replicas=0 >/dev/null
  "${KUBECTL[@]}" wait --for=delete pod -l app.kubernetes.io/name=athena-app --timeout=120s >/dev/null 2>&1 || true

  log "restoring $backup"
  "${KUBECTL[@]}" exec "$reader" -- cat "/backups/$backup" \
    | decrypt \
    | "${KUBECTL[@]}" exec -i statefulset/athena-db -- \
        pg_restore --username=postgres --dbname=athena_db --clean --if-exists \
        --no-owner --role=athena_app --single-transaction --exit-on-error
  log "restore of $backup complete"
}

main "$@"
