#!/usr/bin/env bash
# Write a Kubernetes EncryptionConfiguration so the API server encrypts
# Secrets before storing them in etcd (secretbox: XSalsa20-Poly1305).
#
#   scripts/gen-etcd-encryption.sh [output_dir]
#
# The key is created once and kept; losing it makes stored Secrets unreadable.
set -Eeuo pipefail
umask 077

out_dir="${1:-infra/kind/.secrets}"
file="$out_dir/encryption-config.yaml"

main() {
  command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
  mkdir -p "$out_dir"
  chmod 700 "$out_dir"
  if [ -s "$file" ]; then
    echo "keep     $file"
    return 0
  fi
  cat > "$file" <<YAML
apiVersion: apiserver.config.k8s.io/v1
kind: EncryptionConfiguration
resources:
  - resources: ["secrets"]
    providers:
      - secretbox:
          keys:
            - name: key1
              secret: $(openssl rand -base64 32)
      - identity: {}
YAML
  # The API server runs as root inside the kind node; keep the file private.
  chmod 600 "$file"
  echo "created  $file"
}

main "$@"
