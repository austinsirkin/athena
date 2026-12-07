#!/usr/bin/env bash
# Generate random local secrets for the Kubernetes "local" overlay.
#
#   scripts/gen-secrets.sh [output_dir]
#
# Writes <output_dir>/db.env and <output_dir>/app.env (mode 600). Existing
# files are kept: the database stores the password it was initialised with,
# so silently rotating it would lock the app out. Delete the files (and the
# database volume) to start over.
set -Eeuo pipefail
umask 077

out_dir="${1:-infra/k8s/overlays/local/.secrets}"

random_secret() {
  # $1 = number of random bytes; URL-safe output, no padding/newlines.
  openssl rand -base64 "$1" | tr -d '\n=' | tr '+/' '-_'
}

write_if_absent() {
  local path="$1" content="$2"
  if [ -e "$path" ]; then
    echo "keep     $path (already exists)"
    return 0
  fi
  printf '%s\n' "$content" > "$path"
  chmod 600 "$path"
  echo "created  $path"
}

main() {
  command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"

  local app_db_password
  if [ -e "$out_dir/db.env" ]; then
    app_db_password="$(sed -n 's/^ATHENA_APP_DB_PASSWORD=//p' "$out_dir/db.env")"
    if [ -z "$app_db_password" ]; then
      echo "$out_dir/db.env exists but has no ATHENA_APP_DB_PASSWORD" >&2
      exit 1
    fi
  else
    app_db_password="$(random_secret 32)"
  fi

  write_if_absent "$out_dir/db.env" "POSTGRES_PASSWORD=$(random_secret 32)
ATHENA_APP_DB_PASSWORD=${app_db_password}"

  write_if_absent "$out_dir/app.env" "DJANGO_SECRET_KEY=$(random_secret 48)
POSTGRES_PASSWORD=${app_db_password}"
}

main "$@"
