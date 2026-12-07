#!/usr/bin/env bash
# Inspect or copy the encrypted backups held in the cluster.
#
#   scripts/backups.sh list
#   scripts/backups.sh fetch [dest_dir]   (default: backups/)
#
# Files stay age-encrypted; copying them off the cluster (for example to an
# external drive or object storage) is safe and recommended.
set -Eeuo pipefail

CLUSTER="${CLUSTER:-athena}"
NAMESPACE="${NAMESPACE:-athena}"
DB_IMAGE="${DB_IMAGE:-athena_db:0.1.0}"
KUBECTL=(kubectl --context "kind-${CLUSTER}" -n "$NAMESPACE")
reader="athena-backup-reader-$RANDOM"

die() { echo "backups: ERROR: $*" >&2; exit 1; }

cleanup() {
  "${KUBECTL[@]}" delete pod "$reader" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

reader_overrides() {
  cat <<JSON
{"spec":{"automountServiceAccountToken":false,
 "securityContext":{"runAsNonRoot":true,"runAsUser":999,"fsGroup":999,"seccompProfile":{"type":"RuntimeDefault"}},
 "containers":[{"name":"reader","image":"${DB_IMAGE}","command":["sleep","600"],
   "securityContext":{"allowPrivilegeEscalation":false,"readOnlyRootFilesystem":true,"capabilities":{"drop":["ALL"]}},
   "volumeMounts":[{"name":"backups","mountPath":"/backups","readOnly":true}]}],
 "volumes":[{"name":"backups","persistentVolumeClaim":{"claimName":"athena-backups","readOnly":true}}]}}
JSON
}

start_reader() {
  "${KUBECTL[@]}" run "$reader" --restart=Never --image="$DB_IMAGE" \
    --image-pull-policy=IfNotPresent --overrides="$(reader_overrides)" >/dev/null
  "${KUBECTL[@]}" wait --for=condition=Ready "pod/$reader" --timeout=120s >/dev/null
}

list_backups() {
  "${KUBECTL[@]}" exec "$reader" -- sh -c 'ls -l /backups | grep -E "athena_db-.*\.dump\.age$" || echo "(no backups yet)"'
}

# sha256sum on Linux; macOS has shasum instead.
verify_checksums() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c --quiet "$@"
  else
    shasum -a 256 -c "$@" >/dev/null
  fi
}

fetch_backups() {
  local dest="$1"
  mkdir -p "$dest"
  "${KUBECTL[@]}" exec "$reader" -- tar -C /backups -cf - --exclude='*.partial' . | tar -C "$dest" -xf -
  (cd "$dest" && verify_checksums ./*.sha256) || die "checksum verification failed in $dest"
  echo "copied encrypted backups to $dest (checksums verified)"
}

main() {
  local command="${1:-list}"
  case "$command" in
    list) start_reader; list_backups ;;
    fetch) start_reader; fetch_backups "${2:-backups}" ;;
    *) die "unknown command: $command (use list or fetch)" ;;
  esac
}

main "$@"
