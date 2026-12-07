#!/usr/bin/env bash
# Generate random local secrets for the Kubernetes "local" overlay.
#
#   scripts/gen-secrets.sh [output_dir]
#
# Writes <output_dir>/db.env and <output_dir>/app.env (mode 600). Each key is
# generated only if it is missing: the database keeps the password it was
# initialised with and encrypted rows need their key, so existing values are
# never rotated silently. New keys added in later versions are filled in.
set -Eeuo pipefail
umask 077

out_dir="${1:-infra/k8s/overlays/local/.secrets}"

random_secret() {
  # $1 = number of random bytes; URL-safe output, no padding/newlines.
  openssl rand -base64 "$1" | tr -d '\n=' | tr '+/' '-_'
}

fernet_key() {
  # 32 random bytes, URL-safe base64 with padding (Fernet/MultiFernet format).
  openssl rand -base64 32 | tr -d '\n' | tr '+/' '-_'
}

get_key() {
  # $1 = file, $2 = key; prints the value or nothing.
  [ -f "$1" ] || return 0
  sed -n "s/^$2=//p" "$1" | head -n 1
}

ensure_key() {
  # $1 = file, $2 = key, $3 = value to use when the key is absent.
  local file="$1" key="$2" value="$3"
  if [ -n "$(get_key "$file" "$key")" ]; then
    echo "keep     $file $key"
    return 0
  fi
  printf '%s=%s\n' "$key" "$value" >> "$file"
  chmod 600 "$file"
  echo "created  $file $key"
}

main() {
  command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"
  local db="$out_dir/db.env" app="$out_dir/app.env"

  ensure_key "$db" POSTGRES_PASSWORD "$(random_secret 32)"
  ensure_key "$db" ATHENA_APP_DB_PASSWORD "$(random_secret 32)"
  ensure_key "$db" ATHENA_BACKUP_DB_PASSWORD "$(random_secret 32)"
  local app_db_password
  app_db_password="$(get_key "$db" ATHENA_APP_DB_PASSWORD)"

  ensure_key "$app" DJANGO_SECRET_KEY "$(random_secret 48)"
  ensure_key "$app" POSTGRES_PASSWORD "$app_db_password"
  if [ "$(get_key "$app" POSTGRES_PASSWORD)" != "$app_db_password" ]; then
    echo "POSTGRES_PASSWORD in $app does not match ATHENA_APP_DB_PASSWORD in $db" >&2
    exit 1
  fi
  # Field-level encryption keys: comma-separated, newest first.
  ensure_key "$app" ATHENA_FIELD_ENCRYPTION_KEYS "$(fernet_key)"
  # Keyed hash for searching encrypted fields without decrypting them.
  ensure_key "$app" ATHENA_SEARCH_HMAC_KEY "$(random_secret 32)"
}

main "$@"
