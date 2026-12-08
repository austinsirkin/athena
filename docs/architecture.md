# Architecture

How the containers, Kubernetes objects and code fit together, and where new pieces go.

## Deployment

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
                         entity registry, health checks, SPA shell, wait_for_db /
                         reencrypt_pii commands; tests/test_boundaries.py (module layers)
  accounts/              users, roles, avatars, sign-up (first user becomes Admin),
                         rebuild_blind_indexes command
  cases/                 cases, search and dashboard, review order (review.py), board
                         moves (workflow.py), project board (board.py), deletion log
  projects/              projects, membership, their required review workflow
  tagging/               tag categories (incl. exclusive workflow steps), tags, and the
                         step-change rule hook (rules.py)
  attributes/            Admin-defined custom fields (EAV)
  audit/                 append-only change history
  api/                   REST API (the only DRF code): views, serializers, presenters,
                         permissions, error shape, OpenAPI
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

## Extending the platform

- **Code** follows the module layers in
  [developer-guide.md](developer-guide.md), which also lists the steps for
  adding a feature.
- **Models and migrations** go in new Django apps under `backend/` (add them
  to `INSTALLED_APPS` and to the layer map in `core/tests/test_boundaries.py`). The migration Job applies them on deploy, and new
  app pods stay out of rotation until it finishes.
- **Search.** `pg_trgm`, `btree_gin` and `citext` are installed in every
  database, including the test database. They are trusted extensions, so
  migrations can also declare them (`TrigramExtension()`, `CITextExtension()`,
  `BtreeGinExtension()`) without superuser rights.
- **API routes** go under `/api/v1/` (`backend/api/urls.py`); see
  [docs/api.md](api.md). Regenerate the schema with `make openapi`.
  Everything outside `/api/`, `/admin/`, `/static/` and `/media/` serves the
  React app, so client-side routes work on reload.
- **Front end** builds with Vite to `/static/`. In development, `npm run dev`
  proxies `/api` to a Django dev server on 127.0.0.1:8000, and
  `npm run dev:mock` runs the UI with an in-memory API and demo data. Pages,
  design, security and tests are described in [docs/frontend.md](frontend.md).
- **User images** (such as profile pictures): pods share no filesystem, so
  store them in PostgreSQL or in S3-compatible object storage, not on local
  disk.
- **Database access** from any new workload requires the pod label
  `athena.io/db-client: "true"` and an egress NetworkPolicy to `athena-db`.
