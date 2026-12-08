# Security and encryption

## Security

- **Database not reachable from outside.** `athena-db` is a ClusterIP Service
  with no NodePort, LoadBalancer or Ingress. Nothing but the app port is
  published on the host, and only on 127.0.0.1.
- **Zero-trust networking.** A default-deny NetworkPolicy covers every pod in
  the namespace. The database accepts TCP 5432 only from pods labelled
  `athena.io/db-client=true` (the app and the migration Job) and makes no
  outbound connections. The app may call out only to the database and DNS.
- **Database authentication.** `pg_hba.conf` allows the `postgres` superuser
  only over the local Unix socket (peer auth). Over the network only
  `athena_app` may log in, to its own database, over TLS, with both a
  SCRAM-SHA-256 password and a client certificate. Everything else, including
  any unencrypted connection, is rejected.
- **Locked-down pods.** The namespace enforces the Pod Security "restricted"
  profile. Containers run as non-root fixed UIDs (app 10001, db 999), with a
  read-only root filesystem, all capabilities dropped, no privilege escalation,
  the RuntimeDefault seccomp profile, and no service account token.
- **Supply chain.** Base images pinned by digest, Python wheels verified by
  hash, npm installs from the lockfile, Dependabot configured for every
  ecosystem.
- **Django defaults.** `DEBUG` off and enforced in production settings,
  strict `ALLOWED_HOSTS`, `X-Frame-Options: DENY`, `nosniff`, same-origin
  referrer and opener policies, HttpOnly/SameSite session cookies, 12-character
  minimum passwords, DRF requires authentication by default and throttles
  anonymous and user requests. Health endpoints never reveal error details.
- **API and sign-in.** CSRF on every unsafe request including sign-in, per-IP
  rate limits, per-account lockout, roles re-checked against the database on
  every request, JSON-only bodies with unknown fields rejected. See
  [docs/api.md](api.md#security-design).

## Encryption

Athena is meant to hold medical data, so data is encrypted in transit
everywhere and sensitive fields are encrypted at rest.

| Data | Protection | Where it is enforced |
|---|---|---|
| Browser ↔ app | HTTPS only (TLS 1.2+), HSTS, Secure cookies. There is no plain-HTTP listener. | `backend/gunicorn.conf.py` refuses to start without a certificate |
| Load balancer ↔ app | Still HTTPS: pods only speak TLS. The Gateway component re-encrypts to the pods and verifies their certificate. | `infra/k8s/components/gateway` |
| App ↔ database | Mutual TLS 1.3. The app verifies the server's certificate and host name (`verify-full`) and presents its own client certificate; the server requires both the certificate and the password. | `pg_hba.conf` (`hostssl … clientcert=verify-full`), production settings refuse any other `sslmode` |
| PII and secrets in the database | Field-level encryption (Fernet: AES-128-CBC + HMAC-SHA256) with keys from `ATHENA_FIELD_ENCRYPTION_KEYS`; searchable through keyed hashes (`ATHENA_SEARCH_HMAC_KEY`). Passwords are hashed, never stored. | `backend/core/crypto.py`, `backend/core/fields.py`; see [docs/data-model.md](data-model.md#pii-encryption) |
| Kubernetes Secrets (passwords, keys, certificates) | Encrypted in etcd by the API server (secretbox: XSalsa20-Poly1305) | `infra/kind/cluster.yaml`, verified by `make smoke` |
| Database backups | age (X25519 + ChaCha20-Poly1305) to a public key; the private key never enters the cluster; `pg_dump` is piped into `age`, so no plaintext touches disk | `docker/db/athena-backup.sh` |
| Secret files on your machine | Mode 600 in git-ignored directories | `scripts/gen-*.sh` |

**Key management.** All keys are generated locally with `openssl` and stored
only in Kubernetes Secrets (themselves encrypted in etcd). To rotate the
field-encryption key, prepend a new key to `ATHENA_FIELD_ENCRYPTION_KEYS`
(new data uses it, old data stays readable), re-encrypt existing rows with
`python manage.py reencrypt_pii`, then remove the old key.
`ATHENA_SEARCH_HMAC_KEY` rotates separately: change it, then run
`python manage.py rebuild_blind_indexes`. Certificates are covered under
[Certificates](operations.md#certificates). In a shared or production environment, keep
these keys in a managed KMS or secret store (for example External Secrets
Operator backed by a KMS) rather than in local files.

**Disk encryption.** PostgreSQL has no built-in whole-database encryption.
On a laptop, the database volume lives on your disk, so turn on full-disk
encryption (FileVault, BitLocker or LUKS). In any shared environment, use an
encrypted StorageClass (cloud volumes encrypted with a KMS key, or LUKS on the
nodes). Sensitive fields remain encrypted by the application either way.
