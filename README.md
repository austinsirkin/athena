# Athena

Athena is a clinical case management web application. Staff create and track
cases, move them through review steps that an Admin names, tag and search them,
and see who changed what in each case's history. It is built with Django 5.2 +
Django REST Framework on PostgreSQL, a React + TypeScript front end, and runs
as two containers (`athena_app`, `athena_db`) on Kubernetes.

This README is the guide to running and testing the whole app. Each layer has
a detailed design document:

| Document | Covers |
|---|---|
| [docs/data-model.md](docs/data-model.md) | Schema, roles, tags and review steps, custom fields, PII encryption, search, history, service layer |
| [docs/api.md](docs/api.md) | REST API under `/api/v1/`, sign-in and its security design, errors, concurrency. Schema: [docs/openapi.json](docs/openapi.json) |
| [docs/frontend.md](docs/frontend.md) | Pages, design, API client, accessibility, front-end tests. Screenshots in [docs/screenshots](docs/screenshots) |

## Contents

- [What Athena does](#what-athena-does)
- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Quick start](#quick-start)
- [Using Athena](#using-athena)
- [Developing without the cluster](#developing-without-the-cluster)
- [Everyday commands](#everyday-commands)
- [Configuration](#configuration)
- [Security](#security)
- [Encryption](#encryption)
- [Certificates](#certificates)
- [Backups and restore](#backups-and-restore)
- [Scalability and resilience](#scalability-and-resilience)
- [Testing](#testing)
- [Extending the platform](#extending-the-platform)
- [Assumptions and trade-offs](#assumptions-and-trade-offs)
- [Not yet done](#not-yet-done)

## What Athena does

- **Cases.** Create, view, update and delete cases with a title, description,
  project, assignee, tags and Admin-defined custom fields. Every case gets a
  short public id (for example `C7M2Q9XK4TB`) that never changes.
- **Review steps.** An Admin creates a workflow (an exclusive tag category such
  as "Review") and names its ordered steps ("Triage", "Clinical review",
  "Approved"). A case is at exactly one step at a time; the database enforces it.
- **Project boards.** Every project must be assigned an existing review
  workflow; it is the type of record each case in the project is.
  The project page shows its cases as swim lanes, one per step; Creators and
  Admins drag a card to another lane (or use its Move to menu) to change the
  case's step, with permission checks, history and stale-edit protection.
  Existing cases can be added to a project from its page.
- **Status and history.** The case page shows the current step, tags and
  fields, and an append-only history of every change and who made it.
- **Search.** Live search over case titles, descriptions and ids, and over
  people by part of their name, while their names stay encrypted at rest. The
  cases page lists the 25 most recently updated cases until you search.
- **Roles.** Reader (read), Creator (create and update cases), Admin
  (everything, including deleting cases, roles, projects, tags and custom
  fields). The first account to sign up becomes the Admin.
- **Admin editing.** Admins can edit every field of cases, users and projects
  except the immutable public id.
- **Safe concurrent editing.** Saving a case that someone else changed in the
  meantime is refused with a clear message instead of silently overwriting.

## Architecture

```
           host: https://127.0.0.1  (loopback only, HTTPS only)
                        │
          kind node port 30443 ─► Service athena-app-nodeport (local overlay)
                        │
  future: Gateway / load balancer (TLS) ─► Service athena-app (ClusterIP :443)
                        │
       ┌────────────────┴────────────────┐
       │ Deployment athena-app (2..10)   │  image athena_app
       │ Gunicorn (TLS) ─ Django + DRF   │  React build served by WhiteNoise
       │ /healthz  /readyz  /api/  /...  │
       └────────────────┬────────────────┘
                        │ TCP 5432, mutual TLS 1.3, allowed only for pods
                        │ labelled athena.io/db-client=true (NetworkPolicy)
       ┌────────────────┴────────────────┐
       │ StatefulSet athena-db (1)       │  image athena_db
       │ PostgreSQL 18, PVC 5Gi          │  Service athena-db (ClusterIP only)
       └─────────────────────────────────┘
       Job athena-migrate runs `manage.py migrate` on each deploy.
       CronJob athena-backup writes age-encrypted dumps nightly to a PVC.
```

| Image        | Base                                   | Contents                                                                 |
|--------------|----------------------------------------|--------------------------------------------------------------------------|
| `athena_app` | `python:3.14-slim-trixie` (Debian 13)  | Python 3.14, Django 5.2.17, DRF, psycopg 3, Gunicorn, WhiteNoise, built React app |
| `athena_db`  | `postgres:18.7-trixie` (Debian 13)     | PostgreSQL 18 with `pg_trgm`, `btree_gin`, `citext`, `pg_stat_statements`, hardened config, `age` and the backup script |

Base images are pinned by digest. Python dependencies are installed from a
hash-locked requirements file, and npm dependencies from `package-lock.json`.

Docker image names use underscores (`athena_app`, `athena_db`) as requested.
Kubernetes object names cannot contain underscores, so the cluster objects are
named `athena-app` and `athena-db`.

## Repository layout

```
backend/                 Django project
  athena/settings/       base (env-driven, secure defaults), production, development, test
  athena/config/         small pure helpers: env parsing, database config
  core/                  shared: ids, errors, text cleaning, field encryption, SQL triggers,
                         health checks, SPA shell, wait_for_db / reencrypt_pii /
                         rebuild_blind_indexes commands
  accounts/              users, roles, avatars, sign-up (first user becomes Admin)
  cases/                 cases, case search and dashboard, deletion log
  projects/              projects and membership
  tagging/               tag categories (incl. exclusive workflow steps) and tags
  attributes/            Admin-defined custom fields (EAV)
  audit/                 append-only change history
  api/                   REST API: views, serializers, permissions, error shape, OpenAPI
  requirements/          hash-locked exports of uv.lock (prod, dev)
  gunicorn.conf.py
frontend/                React + TypeScript (Vite, Vitest); e2e/ holds the browser run
docs/                    design documents, OpenAPI schema, screenshots
docker/app/Dockerfile    athena_app: node build → python deps → runtime (+ test target)
docker/db/               athena_db: Dockerfile, postgresql.conf, pg_hba.conf, initdb, TLS entrypoint, backup script
infra/k8s/base/          namespace, network policies, db, app, migrate job, backup CronJob (kustomize)
infra/k8s/overlays/local local cluster: image tags, generated secrets, NodePort
infra/k8s/components/    cert-manager certificates (used by the local overlay), optional Gateway API
infra/kind/cluster.yaml  kind cluster: HTTPS on 127.0.0.1:443, Secrets encrypted in etcd
infra/tests/             manifest invariants and athena_db behaviour tests
scripts/                 dev machine setup, secrets, certificates and etcd key generation, test runners, smoke test
scripts/tests/           bats tests for the shell scripts
Makefile                 entry point for everything
```

## Prerequisites

- Docker 23 or newer (BuildKit is the default)
- [kind](https://kind.sigs.k8s.io/) 0.24 or newer, and `kubectl`
- [uv](https://docs.astral.sh/uv/) (it also installs Python 3.14)
- Node.js 24
- [age](https://age-encryption.org/) for decrypting backups
- GNU `make` 3.82 or newer, `git`, `openssl`, `curl`

Nothing calls a cloud service. Everything runs on your machine.

### Installing them with one script

```bash
scripts/setup-dev.sh            # or: make setup
```

It works on Ubuntu and Debian, on Windows through WSL2 (Ubuntu), and on macOS,
on Intel/AMD and ARM machines. It:

1. Detects the system and refuses clearly where it can't help: WSL1 (it says
   how to convert to WSL2), Git Bash or Cygwin on Windows (it says how to
   install WSL2), or an unsupported CPU.
2. Installs missing system packages: on Ubuntu/Debian with `apt` (`make curl
   git openssl ca-certificates tar xz-utils`, asks before using `sudo`); on
   macOS with Homebrew (`bash make openssl@3`, because macOS ships bash 3.2
   and make 3.81, which are too old for the scripts and the Makefile).
3. Installs pinned versions of kind, kubectl, uv, Node.js and age into
   `~/.local/bin` (no `sudo`). Every download is checked against a SHA-256
   recorded in the script; on a mismatch nothing is installed. A tool already
   on your `PATH` at a version this project supports is left as it is.
4. Adds `~/.local/bin` (and on macOS the Homebrew tools) to your `PATH` in
   your shell's start-up file, inside a marked block it updates in place.
5. Checks Docker is installed and running and says exactly what to do if not.
   On WSL2 that is usually: Docker Desktop for Windows with *Settings >
   Resources > WSL integration* turned on for your distro. To use Docker
   Engine inside WSL2 or on Linux instead, add `--install-docker-engine` (it
   uses Docker's apt repository and checks its signing key fingerprint).
   WSL2 distros often run without systemd, so `systemctl` can't start Docker
   there; the script notices and suggests `sudo service docker start`, or
   turning systemd on (`[boot]` `systemd=true` in `/etc/wsl.conf`, then
   `wsl --shutdown` in PowerShell).
6. Installs Python 3.14 with uv and the project's Python and npm
   dependencies from their lock files.

It ends with a table of what was already there, what it installed and what
still needs you, and exits non-zero if anything is missing. Running it again
is safe: finished steps are skipped.

| Option | Effect |
|---|---|
| `--dry-run` | Show what would be installed; change nothing |
| `--yes` | Don't ask before installing system packages |
| `--prefix DIR` | Install the tools into `DIR/bin` instead of `~/.local/bin` |
| `--install-docker-engine` | Install Docker Engine on Ubuntu/Debian/WSL2 if Docker is missing |
| `--skip-docker` | Don't check Docker |
| `--skip-project-deps` | Don't install Python 3.14 or the project dependencies |
| `--no-modify-path` | Leave your shell start-up files alone |
| `--force` | Install the pinned versions even if suitable ones are already installed |

On WSL2, the repository must live inside Linux (for example `~/athena`), not
under `/mnt/c`: Windows drives are slow from WSL, Docker mounts from there are
unreliable, and they can't keep the generated secret files private. Both
`make setup` and `make up` refuse to run from there; `scripts/move-to-wsl.sh`
(or `make move-to-wsl`) copies the repository to `~/athena` on the same branch
without needing a GitHub sign-in, and `make setup` offers to run it for you.
Both also warn when the checkout is behind GitHub, so fixes aren't missed.

The Docker check says which Docker answered. On WSL2 that's either Docker
Desktop or a Docker Engine installed inside the distro. Each gets its own fix:
for cgroup v1 under Docker Desktop, the `.wslconfig` kernel option and
`wsl --shutdown`; for a local engine that hides Docker Desktop, how to stop it
and switch back. `--install-docker-engine` refuses when Docker Desktop is
installed.

To upgrade a tool, change its version at the top of `scripts/setup-dev.sh`
and replace its four checksums with the ones from that release's checksum
file. The tests fail if any platform is missing a checksum or two share one.

## Quick start

```bash
make up      # create the kind cluster, build both images, load them, deploy
make smoke   # check https://127.0.0.1, database isolation and encryption
```

`make up` generates random secrets, a private certificate authority with the
TLS certificates, and the etcd encryption key the first time (see
[Configuration](#configuration) and [Encryption](#encryption)), runs the
migration Job, and waits until the app is ready. Open <https://127.0.0.1/>.

The app only speaks HTTPS. To avoid the browser warning, trust the local CA
at `infra/k8s/overlays/local/.secrets/tls/ca.crt` (on macOS:
`sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain <ca.crt>`;
on Linux: copy it to `/usr/local/share/ca-certificates/athena.crt` and run
`sudo update-ca-certificates`).

Before creating the cluster, `make up` checks that this machine can run it
(`make preflight` runs only the checks): Docker is running, uses cgroup v2
(current Kubernetes refuses cgroup v1) and has at least 4 GiB of memory and 2
CPUs, and on WSL2 the repository is not on the Windows drive. It warns about
low inotify limits, something already on port 443, or a checkout behind
GitHub. If creating the cluster
still fails, it hides kubeadm's stack trace and says in plain words what
went wrong and what to do (the encryption key can't be read, too many open
files, out of memory or disk, etcd too slow, the API server can't reach etcd,
the kubelet never started it), followed by the error lines that show it. The
full logs go to `.kind-logs/`, and the half-created cluster is removed so
`make up` can simply be run again. It then starts kind's plain default
cluster for a moment: if that works, the problem is in Athena's settings; if
it fails too, Docker on this machine can't run Kubernetes yet.

Port 443 on 127.0.0.1 must be free. To use another port, change `hostPort` in
`infra/kind/cluster.yaml` before creating the cluster.

## Using Athena

1. Open <https://127.0.0.1/> and choose **Create an account**. The first
   account becomes the Admin; later sign-ups start as Readers.
2. Under **Tags & review steps**, create a workflow (for example "Review")
   and add its steps in order. Add free tags such as "Urgent" if you want them.
3. Under **Custom fields**, add any extra case fields (text, number, date,
   choice, and so on). **Remove** deletes a field nobody has filled in. For a
   field records use, it first says how many records hold a value and asks
   before deleting the field and those values; untick **Active** to hide a
   field and keep its values instead.
4. Create a project and choose its review workflow (required: it is the type
   of record its cases are), then **Create case here**
   (or **Add existing cases** to file cases you already have). Pick the
   assignee, the first review step, tags and custom field values.
5. On the project page, drag the case's card to the next step's lane, or open
   the case and choose **Update case**. The history at the bottom of the case
   page records each change.
6. Under **Permissions** (account menu), promote other people to Creator or
   Admin. The last Admin cannot be demoted.

The same flow is automated end to end by `make e2e-browser`
(see [Testing](#testing)).

## Developing without the cluster

- **UI only, no backend:** `cd frontend && npm ci && npm run dev:mock` runs the
  UI with an in-memory API and demo accounts (see
  [docs/frontend.md](docs/frontend.md#running-it)).
- **UI against a Django dev server:** `npm run dev` proxies `/api` to
  `127.0.0.1:8000`. The backend needs PostgreSQL over mutual TLS even in
  development; the quickest way to get one is the `athena_db` image with
  certificates from `scripts/gen-certs.sh`, as `scripts/test-backend.sh` does.
- **Backend tests** always run against a real `athena_db` container:
  `make test-backend`. Extra pytest arguments pass through, for example
  `scripts/test-backend.sh -k cases`.

## Everyday commands

Run `make help` for the full list.

| Command | What it does |
|---|---|
| `make up` | Cluster + cert-manager + images + deploy |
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
  [docs/api.md](docs/api.md#security-design).

## Encryption

Athena is meant to hold medical data, so data is encrypted in transit
everywhere and sensitive fields are encrypted at rest.

| Data | Protection | Where it is enforced |
|---|---|---|
| Browser ↔ app | HTTPS only (TLS 1.2+), HSTS, Secure cookies. There is no plain-HTTP listener. | `backend/gunicorn.conf.py` refuses to start without a certificate |
| Load balancer ↔ app | Still HTTPS: pods only speak TLS. The Gateway component re-encrypts to the pods and verifies their certificate. | `infra/k8s/components/gateway` |
| App ↔ database | Mutual TLS 1.3. The app verifies the server's certificate and host name (`verify-full`) and presents its own client certificate; the server requires both the certificate and the password. | `pg_hba.conf` (`hostssl … clientcert=verify-full`), production settings refuse any other `sslmode` |
| PII and secrets in the database | Field-level encryption (Fernet: AES-128-CBC + HMAC-SHA256) with keys from `ATHENA_FIELD_ENCRYPTION_KEYS`; searchable through keyed hashes (`ATHENA_SEARCH_HMAC_KEY`). Passwords are hashed, never stored. | `backend/core/crypto.py`, `backend/core/fields.py`; see [docs/data-model.md](docs/data-model.md#pii-encryption) |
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
[Certificates](#certificates). In a shared or production environment, keep
these keys in a managed KMS or secret store (for example External Secrets
Operator backed by a KMS) rather than in local files.

**Disk encryption.** PostgreSQL has no built-in whole-database encryption.
On a laptop, the database volume lives on your disk, so turn on full-disk
encryption (FileVault, BitLocker or LUKS). In any shared environment, use an
encrypted StorageClass (cloud volumes encrypted with a KMS key, or LUKS on the
nodes). Sensitive fields remain encrypted by the application either way.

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

## Testing

| Suite | Command | What it covers |
|---|---|---|
| Backend | `make test-backend` | Runs pytest inside the `athena_app` test image against a real `athena_db` container over mutual TLS: the connection is TLS 1.3 with a client certificate; plaintext, missing client certificate and host-name mismatch are all refused; encryption-key validation; HTTPS-only Gunicorn config; env parsing (every failure path), database config, health and migration checks (success, DB down, unexpected errors, pending migrations), probe endpoints, SPA fallback, security headers, `wait_for_db` retries, settings refusing unsafe configuration |
| Front end | `make test-frontend` | TypeScript type-check and Vitest: the API client and every failure mode, the mock API's business rules, validation, and every page against the real routes (see [docs/frontend.md](docs/frontend.md#tests)) |
| Infrastructure | `make test-infra` | Backups: encrypted (no `PGDMP` header or plaintext marker in the file), checksum matches, decrypts only with the right key, full backup → drop → restore round trip, retention, the backup role cannot write, and bad configuration or a rejected login leaves no file behind. Renders the manifests and asserts security invariants (non-root, read-only root, no privilege escalation, pinned images, resources, probes, database not exposed, NetworkPolicy rules, secret references resolve, no secrets in git). Starts `athena_db` and checks start-up refuses missing TLS files and bad passwords, plaintext and certificate-less connections are rejected, superuser network login is rejected, the private key is installed owner-only, the app role is unprivileged and cannot reach other databases |
| End to end | `make up && make smoke` | Against a running cluster: HTTPS on 127.0.0.1 with the certificate verified, plain HTTP and TLS 1.0/1.1 refused, `/readyz` reports the database and migrations OK, a labelled pod reaches the database and an unlabelled pod is blocked, every app database connection is TLS 1.3 with a client certificate, Secrets are encrypted in etcd, only 127.0.0.1:443 is published. Then forces a certificate renewal and checks the app and database serve the new certificates with no pod restarted, and backs up, drops a table, restores it and checks the data came back |
| API | part of `make test-backend` | Every endpoint over HTTP: sign-up, sign-in, CSRF, lockout and rate limits, every role against every route, privacy of user fields, validation and conflict errors, optimistic concurrency, search, dashboard, review workflows, project boards and moving cases between steps, removing custom fields, icons, the error shape, and that the committed OpenAPI schema matches the code |
| Browser | `make e2e-browser` (after `make up`, on an empty database) | Drives the built UI in Chromium against the real API and database at https://127.0.0.1: first sign-up becomes Admin, wrong-password message, review workflow and steps, custom fields, a project on its review workflow, two cases, live search by text and by id, moving a case to the next step with history, the stale-edit conflict, the recent-cases list, adding existing cases from the project page, dragging cards between swim lanes (and the Move to menu) with the move in the case's history, removing an unused custom field and, after confirming the count, a used one, a second user signing up as Reader and being promoted, last-Admin protection, profile picture upload, delete, sign-out. Fails on any page error or API 5xx. Screenshots go to `.e2e/screenshots` |
| Shell scripts | `make test-scripts` | 119 bats tests. `gen-certs.sh`: every certificate has each extension once (the CA used to repeat basicConstraints on OpenSSL 1.1, which Kubernetes rejects), the chain verifies, names and modes are right, a broken CA from an older version is replaced. `cert-status.sh`: an invalid CA, a missing CA Secret, cert-manager down, pending certificates and any other Issuer message each produce a plain cause and fix. Checkout checks: a repository on a Windows drive is refused on WSL, `move-to-wsl.sh` copies it keeping branch and remote and leaving secrets behind, a checkout behind GitHub is flagged. Docker: which engine answered (Docker Desktop or one inside WSL) decides the cgroup v1 fix, a local engine hiding Docker Desktop is flagged, too little memory or CPU stops `make up`, the automatic plain-kind probe after a failure. `scripts/kind-cluster.sh`: the preflight (cgroup v1 on WSL2 and Linux, repository on a Windows drive and its override, Docker down, low limits as warnings); a failed create hides kubeadm's stack trace, names each known cause from the node's logs (unreadable encryption key, inotify, memory kill, disk full, slow etcd, etcd unreachable, API server never started) or shows the API server's own last error, saves the logs and cleans up. `scripts/setup-dev.sh`, with `uname`, `curl`, `docker`, `apt` and Homebrew stubbed: OS, distribution, WSL2/WSL1 and CPU detection; refusals for Git Bash, WSL1 and unknown systems; checksum mismatch, failed and unpinned downloads leave nothing behind; a suitable installed tool is kept, an old one replaced, a wrong version after install is an error; missing packages, no `sudo`, no Homebrew, old macOS make; the `PATH` block is written once and replaced in place; every Docker state (missing on WSL2 with and without Docker Desktop, no permission, too old, daemon stopped with the right fix for Docker Desktop, WSL2 with or without systemd, Linux and macOS); a repository under `/mnt/c` is flagged; usage errors and whole dry and real runs |
| Lint | `make lint` | Ruff, ShellCheck on every shell script and the bats tests, and the OpenAPI drift check (`make openapi` regenerates the schema) |

CI (`.github/workflows/ci.yml`) runs all of these on every pull request.
The kind job builds the images, deploys, runs the smoke test, runs the browser
suite against the fresh cluster (screenshots are kept as a build artifact),
stops and restarts the app and database individually, forces a certificate
renewal, and does a backup, drop and restore round trip, re-running the smoke
test after each.

`.github/workflows/setup-dev.yml` runs `scripts/setup-dev.sh` for real
whenever it changes: in bare Ubuntu 20.04 (OpenSSL 1.1), Ubuntu 24.04 and
Debian 13 containers (no curl,
make or Node to start with), on GitHub's Ubuntu runner with Docker, and on
macOS using the stock bash 3.2. Each runs it twice to check the second run
installs nothing, then lints and tests the project using only the tools it
installed.

## Extending the platform

- **Models and migrations** go in new Django apps under `backend/` (add them
  to `INSTALLED_APPS`). The migration Job applies them on deploy, and new
  app pods stay out of rotation until it finishes.
- **Search.** `pg_trgm`, `btree_gin` and `citext` are installed in every
  database, including the test database. They are trusted extensions, so
  migrations can also declare them (`TrigramExtension()`, `CITextExtension()`,
  `BtreeGinExtension()`) without superuser rights.
- **API routes** go under `/api/v1/` (`backend/api/urls.py`); see
  [docs/api.md](docs/api.md). Regenerate the schema with `make openapi`.
  Everything outside `/api/`, `/admin/`, `/static/` and `/media/` serves the
  React app, so client-side routes work on reload.
- **Front end** builds with Vite to `/static/`. In development, `npm run dev`
  proxies `/api` to a Django dev server on 127.0.0.1:8000, and
  `npm run dev:mock` runs the UI with an in-memory API and demo data. Pages,
  design, security and tests are described in [docs/frontend.md](docs/frontend.md).
- **User images** (such as profile pictures): pods share no filesystem, so
  store them in PostgreSQL or in S3-compatible object storage, not on local
  disk.
- **Database access** from any new workload requires the pod label
  `athena.io/db-client: "true"` and an egress NetworkPolicy to `athena-db`.

## Assumptions and trade-offs

- **kind for the local cluster.** It runs Kubernetes in Docker with no extra
  hypervisor, and its default network plugin enforces NetworkPolicy. The
  manifests are plain Kubernetes and also apply to minikube, k3s or a managed
  cluster with a different overlay.
- **NodePort for local exposure.** The ingress-nginx project has been retired,
  so the local overlay uses a NodePort mapped to 127.0.0.1 and the Gateway API
  is offered as the forward path for real load balancing.
- **One PostgreSQL primary.** Running replicated PostgreSQL by hand is error
  prone. For high availability, move to an operator such as CloudNativePG,
  which keeps the same Service name and credentials model.
- **Local certificate authority.** Certificates come from a CA generated on
  your machine, so the browser warns until you trust it. In production, point
  the HTTPS certificate at a public issuer (for example ACME) and keep the
  internal CA for database traffic.
- **Django 5.2.17** is pinned as the specification requires. Later 5.2.x patch
  releases exist and should be adopted when allowed.

## Not yet done

- **Completing the review workflow.** Review steps exist and are enforced one
  at a time per case, but there are no transition rules yet (any step can
  follow any other), and nothing yet blocks marking a case complete before it
  has been reviewed and approved. Both fit as service functions that inspect
  the case's workflow tag; every board move already goes through one such
  function (see [docs/data-model.md](docs/data-model.md#tags-and-workflows)).
- Email verification, password reset and password change (need an email
  service), and multi-factor sign-in.
- Paging beyond the API's list limits (50 cases per search).
- History lines for a changed project or assignee show the record's id rather
  than its name.
- Point-in-time recovery (continuous WAL archiving); today's backups are
  nightly logical dumps.
- Shipping backups off the node automatically (today: `make backup-fetch`),
  and a `make restore` that takes a fetched file into a new cluster.
- Image signing and vulnerability scanning in CI.
- A production overlay that pulls images from a registry and reads secrets
  from an external secret manager.
