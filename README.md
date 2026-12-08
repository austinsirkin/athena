# Athena

Athena is a clinical case management web application. Staff create and track
cases, move them through review steps that an Admin names, tag and search them,
and see who changed what in each case's history. It is built with Django 5.2 +
Django REST Framework on PostgreSQL and a React + TypeScript front end. Try it
with Docker alone, or run it as two containers (`athena_app`, `athena_db`) on a
local Kubernetes cluster.

![Project board](docs/screenshots/project-board.png)

## Contents

- [Quick start](#quick-start)
- [Stopping and starting](#stopping-and-starting)
- [What Athena does](#what-athena-does)
- [Core and extras](#core-and-extras)
- [Using Athena](#using-athena)
- [API map](#api-map)
- [Architecture](#architecture)
- [Running the tests](#running-the-tests)
- [Assumptions and trade-offs](#assumptions-and-trade-offs)
- [Unfinished work](#unfinished-work)
- [Further documentation](#further-documentation)

## Quick start

Two ways to run it. Both work on Linux, macOS, and Windows through WSL2
(Ubuntu), and neither calls a cloud service or needs real patient data.

### Try it with Docker only

You need [Docker](https://docs.docker.com/get-docker/) (with Compose), `git`
and `make`.

```bash
git clone https://github.com/austinsirkin/athena.git ~/athena
cd ~/athena
make local-up      # build the app image, start it with PostgreSQL
```

Open **<http://127.0.0.1:8000/>** and choose **Create an account**. The first
account becomes the Admin and starts with a ready review workflow. Then run
`make local-demo` to add a demo project with cases at every review step.
`make local-down` stops it (data kept); `make local-reset` deletes the data.
This path uses plain HTTP and development settings; it is for trying the app
([details](docs/setup.md#quick-run-without-kubernetes)).

### Run the production-like setup on local Kubernetes

You need [Docker](https://docs.docker.com/get-docker/) running and `git`;
`make setup` installs everything else.

```bash
git clone https://github.com/austinsirkin/athena.git ~/athena
cd ~/athena
make setup     # install pinned kind, kubectl, uv, Node.js and age, plus project dependencies
               # then open a new terminal so the tools are on your PATH
make up        # create the cluster, build both images, deploy, run migrations
```

Then open **<https://127.0.0.1/>** and choose **Create an account**. The first
account becomes the Admin. `make demo` adds the demo project.

- **Windows (WSL2):** clone inside Linux (`~/athena`), not under `/mnt/c`, and
  turn on Docker Desktop's *Settings > Resources > WSL integration* for your
  distro. `make setup` and `make up` check both and say what to change.
- **Browser warning:** the app only speaks HTTPS, with certificates from a
  certificate authority created on your machine. Accept the warning, or trust
  `infra/k8s/overlays/local/.secrets/tls/ca.crt` to remove it
  ([how](docs/setup.md#what-make-up-does)).
- **Something failed?** `make up` checks the machine first (Docker, cgroup v2,
  memory, port 443) and explains any failure in plain words, with what to do
  next. `make smoke` checks a running cluster end to end.

[docs/setup.md](docs/setup.md) has the full detail: what the setup script
installs and its options, the pre-flight checks, and how to run the UI or
backend without the cluster.

## Stopping and starting

For the Kubernetes setup:

| You want to | Stop with | Start again with | What is kept |
|---|---|---|---|
| Pause the app, leave Kubernetes running | `make stop` | `make start` | Everything |
| Free the CPU and memory (also before closing Docker Desktop or rebooting) | `make cluster-stop` | `make cluster-start` | Everything |
| Remove the app and all its data | `make cluster-down` | `make up` | Only the local secret files |

After a reboot or a Docker Desktop restart, run `make cluster-start`. Run
`make help` for every command; [docs/operations.md](docs/operations.md) covers
configuration, certificates and backups.

## What Athena does

- **Cases** with a title, description, project, assignee, tags and
  Admin-defined custom fields. Each gets a short public id (for example
  `C7M2Q9XK4TB`) that never changes.
- **Review workflows.** A workflow is an ordered list of steps. A new
  installation starts with "Review" (Triage, Clinical review, Approved), and
  Admins can rename, extend or add workflows. Every project must use one; a
  case is at exactly one step at a time, and the database enforces it.
- **Review order and approval.** A case starts at the first step and moves
  forward one step at a time, so it cannot be completed without passing
  every review step. The last step is the approval: only an Admin can move a
  case into it or reopen it. Admins also choose which other steps need an
  Admin. The rules apply however the step is changed (board, case form, API).
  Completion is durable: a workflow edit that would reopen completed cases,
  or complete cases nobody approved, is refused.
- **Project boards.** A project's cases appear as swim lanes, one per step.
  Creators and Admins drag a card to change its step, with permission checks,
  history and stale-edit protection.
- **Status and history.** The case page shows where the case is in its
  review (current step, what comes next, whether it waits for an Admin, or
  complete) with a button for the next move, plus tags, fields, and an
  append-only history of every change and who made it.
- **Search.** Live search over case titles, descriptions and ids, and over
  people by part of their name while names stay encrypted at rest.
- **Roles.** Reader (read), Creator (create and update cases), Admin
  (everything else, including deletes, roles and configuration). Admins can
  edit every field of cases, users and projects except the public id.
- **Safe concurrent editing.** Every edit carries the version it was based
  on; saving a case or project someone else changed in the meantime is
  refused with a clear message instead of silently overwriting.
- **Security.** HTTPS only, mutual TLS between app and database, field-level
  encryption of personal data, encrypted backups, locked-down pods
  ([docs/security.md](docs/security.md)).

## Core and extras

The core is what the case workflow needs, and it is where review should
start:

| Core | Where |
|---|---|
| Cases: create, view, edit, search | `backend/cases/services.py`, `queries.py` |
| One review workflow from creation to approval, with invalid moves refused | `backend/cases/review.py` (the whole policy), `workflow.py` (board moves) |
| Status and history of each case | `cases.review.review_status`, `backend/audit/` |
| A JSON API over those service functions | `backend/api/` |
| Tests of success and failure paths | `backend/cases/tests/`, `backend/api/tests/` |
| A React + TypeScript UI for the flow | `frontend/src/pages/` |

The extras make it closer to a service other engineers would run, and each
can be left out without touching the core: the Kubernetes deployment
(`infra/`, `docker/db`, `scripts/`), HTTPS and mutual TLS to the database,
field-level encryption of personal data, encrypted backups, custom fields,
free tags, project boards and profile pictures. The Docker-only quick run
skips the platform extras entirely.

## Using Athena

1. Open <https://127.0.0.1/> and choose **Create an account**. The first
   account becomes the Admin; later sign-ups start as Readers.
2. The starter workflow "Review" (Triage, Clinical review, Approved) is
   ready. Under **Tags & review steps** you can rename or extend it, or add
   other workflows. Tick **Needs Admin** on any step only Admins may move
   cases into (the last step always needs one). Add free tags such as
   "Urgent" if you want them. To skip steps 3 and 4, run `make local-demo`
   (or `make demo`) for a demo project with cases at every step.
3. Under **Custom fields**, add any extra case fields (text, number, date,
   choice, and so on). **Remove** deletes a field nobody has filled in. For a
   field records use, it first says how many records hold a value and asks
   before deleting the field and those values; untick **Active** to hide a
   field and keep its values instead.
4. Create a project and choose its review workflow (required: it is the type
   of record its cases are), then **Create case here**
   (or **Add existing cases** to file cases you already have). Pick the
   assignee, the first review step, tags and custom field values.
5. On the project page, drag the case's card to the next step's lane (or use
   its **Move to** menu), or open the case and use the button under **Review
   status**. Cases move one step at a time; an Admin approves the last step.
   The history at the bottom of the case page records each change.
6. Under **Permissions** (account menu), promote other people to Creator or
   Admin. The last Admin cannot be demoted.

The same flow is automated end to end by `make e2e-browser`
(see [Running the tests](#running-the-tests)).

## API map

A JSON API under `/api/v1/`, used by the React app and open to other
clients. Sign-in uses a session cookie plus a CSRF token; errors share one
shape, `{"code", "message", "field_errors"?}`. Every role check runs on the
server.

```mermaid
flowchart LR
  client["Browser / client"] -->|HTTPS| api["/api/v1/"]
  client --> probes["/healthz, /readyz"]
  api --> auth["auth<br/>csrf, signup, login,<br/>logout, me"]
  api --> cases["cases<br/>search, recent, latest, deleted,<br/>detail, step, history, tags"]
  api --> users["users<br/>search, recent, profile, role,<br/>avatar, cases, history, tags"]
  api --> projects["projects<br/>list, detail, board, history,<br/>members, tags"]
  api --> tags["tags and workflows<br/>tags, tag-categories"]
  api --> fields["custom fields<br/>attributes, usage"]
  api --> meta["meta<br/>meta, schema"]
```

| Group | Main routes | Read | Change |
|---|---|---|---|
| Auth | `auth/csrf`, `auth/signup`, `auth/login`, `auth/logout`, `auth/me` | anyone | anyone |
| Cases | `cases`, `cases/{id}`, `cases/{id}/step`, `cases/{id}/history`, `cases/{id}/tags` | signed in | Creator (delete: Admin) |
| Users | `users`, `users/{id}`, `users/{id}/role`, `users/{id}/avatar`, `users/{id}/tags` | signed in | self for own profile, otherwise Admin |
| Projects | `projects`, `projects/{id}`, `projects/{id}/board`, `projects/{id}/members/{user}` | signed in | Admin |
| Tags and workflows | `tags`, `tags/{id}`, `tag-categories`, `tag-categories/{id}` | signed in | Creator for plain tags, Admin for workflows |
| Custom fields | `attributes`, `attributes/{id}`, `attributes/{id}/usage` | signed in | Admin |
| Meta | `meta`, `schema` (OpenAPI) | anyone | |
| Probes | `/healthz` (process), `/readyz` (database and migrations) | anyone | |

[docs/api.md](docs/api.md) lists every method with its parameters, role and
errors. The OpenAPI schema is in [docs/openapi.json](docs/openapi.json) and
served at `GET /api/v1/schema`.

## Architecture

```
 https://127.0.0.1 (loopback only, HTTPS only)
        │
 Deployment athena-app (2..10 pods, image athena_app)
   Gunicorn with TLS ─ Django + DRF ─ React build
        │  mutual TLS 1.3; NetworkPolicy allows only labelled pods
 StatefulSet athena-db (image athena_db)
   PostgreSQL 18 on a persistent volume, nightly age-encrypted backups
```

The backend is a modular monolith: one Django service split into modules
(`accounts`, `audit`, `tagging`, `attributes`, `projects`, `cases`) that
call each other only through service functions, with the boundaries
enforced by a test. The API is a thin layer: each view calls one service
function, which does validation, permission checks, locking, auditing and
the transaction. [docs/developer-guide.md](docs/developer-guide.md) is the
short read for a new developer. Docker
images are `athena_app` and `athena_db`; Kubernetes names cannot contain
underscores, so the cluster objects are `athena-app` and `athena-db`.
[docs/architecture.md](docs/architecture.md) has the full deployment, the
repository layout and where new code goes.

## Running the tests

`make test` runs every suite below. Tests run against a real PostgreSQL
container over mutual TLS and need no cloud service or real patient data.

| Command | Covers |
|---|---|
| `make test-backend` | Models, services, every API endpoint for every role, security settings, database TLS |
| `make test-frontend` | Type-check and Vitest: API client, mock API rules, every page |
| `make test-infra` | Manifest security invariants, `athena_db` image behaviour, encrypted backup and restore |
| `make test-scripts` | bats tests for the setup, certificate and cluster scripts |
| `make lint` | Ruff, ShellCheck and the OpenAPI drift check |
| `make smoke` (after `make up`) | The running cluster: HTTPS, isolation, encryption, certificate renewal, backup round trip |
| `make e2e-browser` (after `make up`, empty database) | The whole UI in Chromium against the real API, from first sign-up to delete |

CI runs all of them on every pull request, including the browser suite on a
fresh kind cluster. [docs/testing.md](docs/testing.md) lists what each suite
checks.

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
- **Django 5.2.17** is pinned. Later 5.2.x patch releases exist and should be
  adopted when allowed.

- **Modular monolith, not separate services.** Moving a case updates the
  case, its step and its history in one database transaction; separate
  services would lose that guarantee. The module boundaries are enforced so
  a module can be split out later.
- **The last step is the approval.** Completion means reaching a workflow's
  last step, which only an Admin can do, and only from the step before it.
  Sending a case back (any earlier step) is how a reviewer asks for changes.
- **Completion follows the step, and the step is protected.** Rather than a
  separate "completed" flag that could disagree with the step, a case is
  complete while it sits on the last step, and workflow edits that would
  change which step is last are refused while cases sit on it. The history
  records every move into and out of the last step.
- **Workflows are data, not code.** Steps are Admin-named records, so a team
  can change its review without a deploy. A fresh installation gets a
  starter workflow so the core flow works from the first sign-up.
- **Three roles.** Readers read; Creators create and update cases; Admins
  also delete, approve, and manage people and configuration. The first
  account is the Admin.
- **Two ways to run.** Docker Compose for trying the app; Kubernetes for the
  production-like setup (HTTPS, mutual TLS to the database, isolation,
  backups). Both run the same image.

## Unfinished work

What I would do next, in order:

1. **Four-eyes approval.** Any Admin can approve, including the person who
   created the case or moved it to review. A rule requiring a different
   approver plugs into the same hook as the review order
   ([docs/data-model.md](docs/data-model.md#review-order-casesreview)).
2. **An explicit "changes requested" outcome.** Today a reviewer sends a
   case back to an earlier step; a named outcome with a required reason
   would make the history clearer.
3. **Archived projects** stop board moves but their cases can still be
   edited; whether archived should mean read-only is an open decision.
4. **User edits have no version check**, unlike cases and projects.
5. **History lines for a changed project or assignee** show the record's id
   rather than its name.
6. **Paging** beyond the API's list limits (50 cases per search).
7. Email verification, password reset and password change (need an email
   service), and multi-factor sign-in.

Platform follow-ups, after the product items: point-in-time recovery
(continuous WAL archiving) instead of nightly logical dumps; shipping backups
off the node automatically and a `make restore` from a fetched file; image
signing and vulnerability scanning in CI; a production overlay that pulls
images from a registry and reads secrets from an external secret manager.

## Further documentation

| Document | Covers |
|---|---|
| [docs/setup.md](docs/setup.md) | The Docker-only quick run, prerequisites, the setup script, pre-flight checks, developing without the cluster |
| [docs/operations.md](docs/operations.md) | Everyday commands, configuration and environment variables, certificates, backups, scaling |
| [docs/security.md](docs/security.md) | Network isolation, sign-in protection, encryption in transit and at rest, key rotation |
| [docs/developer-guide.md](docs/developer-guide.md) | Start here to change the code: module layers, how a request travels, conventions, adding a feature |
| [docs/architecture.md](docs/architecture.md) | Deployment, repository layout, extending the platform |
| [docs/data-model.md](docs/data-model.md) | Schema, roles, tags and review steps, custom fields, PII encryption, search, history |
| [docs/api.md](docs/api.md) | Every endpoint, sign-in design, errors, review order, concurrency |
| [docs/frontend.md](docs/frontend.md) | Pages, design, API client, accessibility. Screenshots in [docs/screenshots](docs/screenshots) |
| [docs/testing.md](docs/testing.md) | What every test suite checks, and CI |
| [docs/evaluation.md](docs/evaluation.md) | Review of functionality, security, performance and scalability, with open items |
