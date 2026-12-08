# Running and operating Athena

Day-to-day commands, configuration, certificates, backups and how the deployment scales.

## Everyday commands

Run `make help` for the full list.

| Command | What it does |
|---|---|
| `make up` | Cluster + cert-manager + images + deploy |
| `make demo` | Add the demo project with cases at every review step (after the first sign-up) |
| `make local-up` / `make local-down` | The quick run without Kubernetes (see [setup](setup.md#quick-run-without-kubernetes)) |
| `make start` / `make stop` | Start or stop the database and app together (data is kept) |
| `make cluster-stop` / `make cluster-start` | Stop or start everything, including the kind node itself (data is kept) |
| `make start-db` / `make stop-db` | Start or stop only the database |
| `make start-app` / `make stop-app` | Start or stop only the app |
| `make deploy` | Re-apply manifests and run migrations (after `make build load`) |
| `make migrate` | Run migrations again |
| `make renew-certs` | Renew every certificate now (normally automatic) |
| `make status` | Pods, services, policies, volumes |
| `make logs-app` / `make logs-db` | Follow logs |
| `make psql` | psql inside the database pod (local socket, not over the network) |
| `make backup` / `make backups` | Run an encrypted backup now / list backups |
| `make backup-fetch` | Copy the encrypted backups to `./backups` |
| `make restore BACKUP=latest CONFIRM=yes` | Restore a backup (replaces the database contents) |
| `make test` | Every test suite |
| `make cluster-down` | Delete the cluster **and its data** |

Stopping scales a workload to zero, so the database volume, secrets and
configuration all survive and `make start` brings back the same state.

### Stopping, restarting and removing

| You want to | Stop with | Start again with | What is kept |
|---|---|---|---|
| Pause the app, leave Kubernetes running | `make stop` | `make start` | Everything |
| Stop everything and free the CPU and memory (also before closing Docker Desktop or rebooting) | `make cluster-stop` | `make cluster-start` | Everything |
| Remove the app and all its data | `make cluster-down` | `make up` | Only the files on your machine (below) |

`make cluster-stop` shuts the app and then PostgreSQL down cleanly, and then
stops the kind node container. `make cluster-start` starts the node, waits for
Kubernetes, then starts the database and the app. After a reboot or a Docker
Desktop restart the node may stay stopped; if `make status` cannot reach the
cluster, run `make cluster-start`.

`make cluster-down` deletes the kind cluster: the database, the in-cluster
backups and every Kubernetes Secret are gone. These files on your machine are
kept, and `make up` reuses them:

| Path | Contents |
|---|---|
| `infra/k8s/overlays/local/.secrets/` | database passwords, Django and field-encryption keys, the local CA (so the browser keeps trusting it), the backup key pair |
| `infra/kind/.secrets/` | the etcd encryption key |
| `backups/` | encrypted backups you copied out with `make backup-fetch` |

To keep the data across `make cluster-down`, run `make backup` and
`make backup-fetch` first. Keep `.secrets/backup/identity.txt`: it is the
only key that can decrypt those files. Note that `make restore` reads only
from the cluster's backup volume; there is no target yet that restores a
fetched file into a new cluster.

For a completely fresh start, run `make cluster-down`, then delete
`infra/k8s/overlays/local/.secrets/` and `infra/kind/.secrets/`. The next
`make up` generates new keys and a new CA, which you then trust in the
browser again. Encrypted data and backups made with the old keys can no
longer be read, so do this only when you no longer need them.

If your network intercepts TLS (a corporate proxy), pass its CA bundle to image
builds with `EXTRA_CA=/path/to/ca.pem`. It is mounted as a BuildKit secret and
never stored in an image layer.

## Configuration

### Secrets

`make secrets` (also run by `make deploy`) writes, under
`infra/k8s/overlays/local/.secrets/` (mode 600, ignored by git):

| File | Contents | Used by |
|---|---|---|
| `db.env` | `POSTGRES_PASSWORD` (superuser), `ATHENA_APP_DB_PASSWORD` | `athena-db` |
| `app.env` | `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD` (same as `ATHENA_APP_DB_PASSWORD`), `ATHENA_FIELD_ENCRYPTION_KEYS`, `ATHENA_SEARCH_HMAC_KEY` | `athena-app`, `athena-migrate` |
| `db.env` (cont.) | `ATHENA_BACKUP_DB_PASSWORD` | `athena-db`, `athena-backup` |
| `tls/ca.crt`, `tls/ca.key` | the local certificate authority (`CA_ONLY=1 scripts/gen-certs.sh`); cert-manager issues every other certificate from it | cert-manager (`athena-ca` Secret) |
| `backup/identity.txt` | **private** age key that decrypts backups; never sent to the cluster | you, when restoring |
| `backup/recipients.txt` | public age key; becomes the `athena-backup-recipients` ConfigMap | `athena-backup` |

`make cluster-up` also writes `infra/kind/.secrets/encryption-config.yaml`,
the key the API server uses to encrypt Secrets in etcd.

Existing values are never overwritten: the database keeps the password it was
initialised with, encrypted data needs its keys, and missing keys added by
newer versions are filled in. Kustomize turns them into Secrets with hash-suffixed
names, so a changed secret rolls the pods that use it. Nothing secret is
committed, and the base manifests contain no Secret objects.

### App environment variables

Non-secret values live in the `athena-app-config` ConfigMap
(`infra/k8s/base/app/configmap.yaml`).

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | required | from `app.env` |
| `DJANGO_SETTINGS_MODULE` | `athena.settings.production` | refuses `DJANGO_DEBUG=true` |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | comma-separated |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://127.0.0.1,https://localhost` | |
| `DJANGO_LOG_LEVEL` | `info` | |
| `DJANGO_SECURE_COOKIES` | `true` | Secure flag on session and CSRF cookies |
| `DJANGO_HSTS_SECONDS` | `31536000` | HTTP Strict Transport Security |
| `DJANGO_TRUST_X_FORWARDED_PROTO` | `false` | set only behind a TLS-terminating proxy |
| `GUNICORN_CERTFILE` / `GUNICORN_KEYFILE` | required | HTTPS certificate; Gunicorn will not start without it |
| `ATHENA_FIELD_ENCRYPTION_KEYS` | required | Fernet keys for field-level encryption, comma-separated, newest first |
| `ATHENA_SEARCH_HMAC_KEY` | required | key for blind indexes over encrypted fields (at least 32 bytes) |
| `POSTGRES_HOST` | required (`athena-db`) | the ClusterIP Service |
| `POSTGRES_PORT` | `5432` | |
| `POSTGRES_DB` | required (`athena_db`) | |
| `POSTGRES_USER` | required (`athena_app`) | |
| `POSTGRES_PASSWORD` | required | from `app.env` |
| `POSTGRES_SSLMODE` | `verify-full` | production settings refuse anything else |
| `POSTGRES_SSLROOTCERT` | required with `verify-*` | CA that signed the database certificate |
| `POSTGRES_SSLCERT` / `POSTGRES_SSLKEY` | set together | client certificate for mutual TLS |
| `POSTGRES_CONN_MAX_AGE` | `60` | seconds; persistent connections |
| `POSTGRES_CONNECT_TIMEOUT` | `5` | seconds |
| `POSTGRES_STATEMENT_TIMEOUT_MS` | `30000` | server-side query timeout |
| `GUNICORN_WORKERS` / `GUNICORN_THREADS` | `3` / `4` | per pod |
| `ATHENA_RATE_LOGIN` / `ATHENA_RATE_SIGNUP` | `10/min` / `20/hour` | per-client sign-in and sign-up limits |
| `ATHENA_RATE_ANON` / `ATHENA_RATE_USER` | `60/min` / `600/min` | global per-client and per-user limits |
| `ATHENA_LOGIN_MAX_FAILURES` | `5` | failed sign-ins before an account is locked |
| `ATHENA_LOGIN_WINDOW_SECONDS` / `ATHENA_LOGIN_LOCK_SECONDS` | `900` / `900` | counting window and lock length |
| `DJANGO_NUM_PROXIES` | unset | trusted reverse proxies in front of the app, so limits use the real client address |

A missing or malformed value stops the process at start-up with a message
naming the variable, instead of failing on the first request.

### Database

The `athena_db` image creates, on first start with an empty volume:

- role `athena_app`: login, not superuser, no CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS
- database `athena_db`, owned by `athena_app`, UTF-8, data checksums on
- extensions `pg_trgm`, `btree_gin`, `citext` (also in `template1`) and `pg_stat_statements`

It refuses to start without `tls.crt`, `tls.key` and `ca.crt` mounted at
`/etc/athena/tls`, and refuses to initialise if `ATHENA_APP_DB_PASSWORD` is
missing or shorter than 16 characters.

## Certificates

[cert-manager](https://cert-manager.io) (installed by `make up`, pinned
version) issues every TLS certificate from the local CA and renews it
automatically:

| Certificate (Secret) | Used for |
|---|---|
| `athena-db-tls` | PostgreSQL server identity |
| `athena-app-https` | HTTPS at 127.0.0.1 and in-cluster |
| `athena-app-db-tls` | the app's client certificate for the database (CN `athena_app`) |
| `athena-backup-db-tls` | the backup job's client certificate (CN `athena_backup`) |

If `make deploy` finds the Issuer or the certificates not ready, it stops and
runs `scripts/cert-status.sh` (also `make cert-status`), which says what is
wrong in plain words, with the Issuer's and each Certificate's status and
cert-manager's recent errors. `scripts/gen-certs.sh` writes its own OpenSSL
config rather than relying on the system's, so the CA is the same on OpenSSL
1.1 and 3.x, and refuses any certificate that repeats an extension.

Each lasts 90 days and is renewed 30 days before it expires, with a new
private key each time. Nothing restarts when a certificate is renewed:

- **App:** Gunicorn checks the certificate files on each new connection and
  loads the renewed certificate as soon as Kubernetes updates the Secret. If
  a renewed pair cannot be loaded, it keeps serving the previous one and logs
  the error.
- **Database:** the image's entrypoint checks every 30 seconds, installs a
  renewed certificate and asks PostgreSQL to reload. Open connections are not
  interrupted. If the new pair is invalid, PostgreSQL keeps the old one.
- **Database clients** (app, backups) read their client certificate on every
  new connection.

CI forces a renewal on every pull request (`scripts/verify-cert-rotation.sh`)
and checks that the app and the database present the new certificates
without any pod restarting. `make renew-certs` triggers the same renewal by
hand.

The CA itself (10 years) is created once on your machine. To replace it,
delete `infra/k8s/overlays/local/.secrets/tls/ca.*` and run `make deploy`.
cert-manager then reissues everything from the new CA. Trust the new
`ca.crt` in your browser afterwards.

## Backups and restore

A CronJob (`athena-backup`, 02:00 UTC daily) takes a logical backup of
`athena_db`:

- It connects as `athena_backup`, a **read-only** role (`pg_read_all_data`,
  read-only transactions) over the same mutual TLS as the app, with its own
  client certificate.
- `pg_dump` output is piped straight into `age`, encrypted to the public key
  in `.secrets/backup/recipients.txt`. Nothing unencrypted is ever written.
- Each backup gets a SHA-256 checksum. Files are written under a temporary
  name and renamed when complete, so a failed run leaves nothing behind.
- The newest 14 backups are kept on the `athena-backups` volume.

The **private key** (`infra/k8s/overlays/local/.secrets/backup/identity.txt`)
is the only way to read a backup. It stays on your machine and never enters
the cluster, so someone who compromises the cluster still cannot read the
backups. Keep a copy of it somewhere safe. Without it, the backups cannot be
restored.

`make restore BACKUP=<file|latest> CONFIRM=yes`:
1. checks the backup's checksum,
2. scales the app to zero,
3. streams the encrypted file out of the cluster, decrypts it on your machine
   and streams it into `pg_restore` in the database pod,
4. scales the app back up.

Plaintext only ever exists in the pipe. The restore runs in a single
transaction, so a failed restore changes nothing. CI runs a full backup,
drop and restore cycle on every pull request.

`make backup-fetch` copies the encrypted files to `./backups` (ignored by git)
after checking their checksums. They are safe to keep anywhere, including
cloud storage.

## Scalability and resilience

- **Stateless app tier.** Sessions are stored in PostgreSQL, so any app pod can
  serve any request. A HorizontalPodAutoscaler scales 2 to 10 pods on CPU
  (install metrics-server with `make metrics-server` for it to act). The
  Deployment leaves the replica count to the HPA, so re-deploying never
  shrinks a scaled-out app.
- **Ready for a load balancer.** The `athena-app` ClusterIP Service is the
  stable target for an Ingress controller, a Gateway API implementation
  (`infra/k8s/components/gateway`) or a cloud load balancer. Readiness gates
  traffic: `/readyz` passes only when the database answers and every migration
  shipped with the running code is applied. Rolling updates use
  `maxUnavailable: 0`, a `preStop` delay lets load balancers drain a pod
  before it stops, and a PodDisruptionBudget keeps at least one pod during
  node maintenance.
- **Liveness is independent of the database.** `/healthz` checks only the
  process, so a database outage marks pods unready instead of restarting them.
- **Database durability.** StatefulSet with a persistent volume that is kept
  even if the StatefulSet is deleted; `fsync`, full-page writes and data
  checksums on; fast, clean shutdown on stop; `wal_level=replica` so streaming
  replicas can be added later. Server-side statement, lock and idle-transaction
  timeouts stop runaway queries.
