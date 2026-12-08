#!/usr/bin/env bash
# Create the age key pair for encrypted backups.
#
#   scripts/gen-backup-key.sh [output_dir]
#
# <output_dir>/identity.txt   PRIVATE key. Needed to restore. Never put it in
#                             the cluster; keep a copy somewhere safe (password
#                             manager, offline media). Losing it makes every
#                             backup unreadable.
# <output_dir>/recipients.txt public key; the cluster encrypts backups to it.
#
# Uses a local `age-keygen` if installed, otherwise the one in the athena_db
# image ($AGE_IMAGE, default athena_db:0.1.0). Existing keys are kept.
set -Eeuo pipefail
umask 077

out_dir="${1:-infra/k8s/overlays/local/.secrets/backup}"
AGE_IMAGE="${AGE_IMAGE:-athena_db:0.1.0}"

keygen() {
  if command -v age-keygen >/dev/null 2>&1; then
    age-keygen 2>/dev/null
  else
    docker run --rm --entrypoint age-keygen "$AGE_IMAGE" 2>/dev/null
  fi
}

main() {
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"
  if [ -s "$out_dir/identity.txt" ] && [ -s "$out_dir/recipients.txt" ]; then
    echo "keep     $out_dir/identity.txt"
    return 0
  fi
  local identity
  identity="$(keygen)" || { echo "age-keygen failed (install age, or build $AGE_IMAGE)" >&2; exit 1; }
  printf '%s\n' "$identity" > "$out_dir/identity.txt"
  sed -n 's/^# public key: //p' "$out_dir/identity.txt" > "$out_dir/recipients.txt"
  grep -qE '^age1[0-9a-z]+$' "$out_dir/recipients.txt" || { echo "could not read public key" >&2; exit 1; }
  chmod 600 "$out_dir/identity.txt" "$out_dir/recipients.txt"
  echo "created  $out_dir/identity.txt (PRIVATE: back it up off the cluster)"
}

main "$@"
