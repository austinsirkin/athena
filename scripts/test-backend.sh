#!/usr/bin/env bash
# Run the backend test suite inside the athena_app "test" image against a
# throwaway athena_db container on a private network, over mutual TLS
# (verify-full), exactly as in production. Cleans up on exit.
set -Eeuo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/tls-volume.sh
source "$here/lib/tls-volume.sh"

DB_IMAGE="${DB_IMAGE:-athena_db:test}"
TEST_IMAGE="${TEST_IMAGE:-athena_app:test}"
suffix="$(openssl rand -hex 4)"
network="athena-backend-test-${suffix}"
db="athena-db-${suffix}"
db_tls="athena-db-tls-${suffix}"
app_tls="athena-app-tls-${suffix}"
app_pw="$(openssl rand -hex 24)"
certs="$(mktemp -d)"

cleanup() {
  docker rm -f "$db" >/dev/null 2>&1 || true
  docker volume rm -f "$db_tls" "$app_tls" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -rf "$certs"
}
trap cleanup EXIT

wait_healthy() {
  local name="$1" tries=90
  while [ "$tries" -gt 0 ]; do
    if [ "$(docker inspect -f '{{.State.Health.Status}}' "$name")" = "healthy" ]; then
      return 0
    fi
    tries=$((tries - 1))
    sleep 1
  done
  echo "database container $name never became healthy" >&2
  docker logs "$name" >&2 || true
  return 1
}

"$here/gen-certs.sh" "$certs" >/dev/null
tls_volume "$db_tls" 999 "$DB_IMAGE" "$certs" tls.crt=db.crt tls.key=db.key ca.crt=ca.crt
tls_volume "$app_tls" 10001 "$DB_IMAGE" "$certs" \
  ca.crt=ca.crt db-client.crt=db-client.crt db-client.key=db-client.key

docker network create --internal "$network" >/dev/null
docker run -d --name "$db" --network "$network" --network-alias athena-db \
  -v "$db_tls:/etc/athena/tls:ro" \
  -e POSTGRES_PASSWORD="$(openssl rand -hex 24)" \
  -e ATHENA_APP_DB_PASSWORD="$app_pw" \
  -e ATHENA_APP_DB_ALLOW_CREATEDB=true \
  "$DB_IMAGE" >/dev/null
wait_healthy "$db"

docker run --rm --network "$network" -v "$app_tls:/etc/athena/tls:ro" \
  -e POSTGRES_HOST=athena-db -e POSTGRES_PASSWORD="$app_pw" \
  "$TEST_IMAGE" pytest -p no:cacheprovider -q "$@"
