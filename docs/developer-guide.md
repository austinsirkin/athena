# Developer guide

A short read before your first change. It covers how the code is organised,
how a request travels through it, and the steps for adding a feature. The
rest of `docs/` has the detail when you need it.

## Run it

```
make setup                 # once: pinned tools and project dependencies
make up                    # build, deploy to a local kind cluster, https://127.0.0.1
make test                  # every suite; make test-backend / test-frontend for one
cd frontend && npm run dev:mock   # the UI alone, against an in-memory API
```

## How the code is organised

Athena is one Django service (a modular monolith) plus a React UI. The
backend is split into modules that talk to each other only through their
public service functions. `backend/core/tests/test_boundaries.py` reads
every import and fails the build when a module reaches somewhere it
shouldn't, so these rules always hold:

| Module | Owns | May use |
|---|---|---|
| `core` | ids, errors, text cleaning, encryption, the entity registry | nothing else |
| `audit` | the append-only history log | core |
| `tagging` | tags, categories, review steps, the step-change rule hook | core, audit, the User model |
| `attributes` | Admin-defined custom fields (EAV) | core, audit, the User model |
| `accounts` | users, roles, sign-in, avatars | the modules above |
| `projects` | projects, members, their review workflow | the modules above |
| `cases` | cases, search, the review order, board moves | the modules above |
| `api` | HTTP only: DRF views, serializers, presenters, the OpenAPI schema | everything |

Only `api` imports Django REST framework. Names starting with `_` stay
private to their module. Each module can therefore be moved into its own
service later by putting an HTTP client in front of its service functions.

## How a request travels

```
HTTP → api/urls.py → api/views/<area>.py      validate the body (serializers.py), check the role class
     → <module>/services.py                    the business rule, inside transaction.atomic
         require_role(...)                     every service checks the role itself
         get_entity(..., for_update=True)      lock the row
         compare expected_version              409 stale_version if someone saved first
         change, then record_event(...)        history row in the same transaction
     → api/presenters.py → serializers.py       shape the response
errors: services raise core.exceptions.* → api/errors.py → {code, message, field_errors}
```

The rules live in services, not views, so tests, management commands and
any future service share one source of truth. Views stay thin.

## Conventions

- **Services take public ids and an actor** and raise `ValidationFailed`
  (400), `PermissionDenied` (403), `NotFound` (404) or `Conflict` (409).
  Never return an error value.
- **Small functions.** One job each, named for what they decide
  (`check_movable`, `skipped_steps`). Pure helpers are easy to unit test.
- **Every change is audited** through `audit.services.record_event` in the
  same transaction.
- **Versions.** Cases and projects carry `version`; edits require
  `expected_version`.
- **PII and secrets only are encrypted** (`core.fields`); other fields stay
  plain and searchable.
- **The frontend mirrors the API's rules** in `MockApi`, so UI tests catch
  behaviour the real API would refuse. Change both together.

## Adding a feature

1. **Pick the module** that owns the data. If it is new, add a Django app
   under `backend/`, put it in `INSTALLED_APPS`, and give it a row in
   `ALLOWED` in `core/tests/test_boundaries.py`.
2. **Model and migration** (`uv run python manage.py makemigrations`). For a
   new record type that takes tags, custom fields or history, register it in
   `core/entities.py` and `core/registry.py`.
3. **Service functions** in `<module>/services.py`, following the steps under
   "How a request travels". Write their unit tests in `<module>/tests/`,
   failure paths included.
4. **A rule on review steps?** Register a function with `tagging.rules`
   from your app's `AppConfig.ready` (see `cases/apps.py` and
   `cases/review.py`). It runs on every step change, however it is made.
5. **HTTP.** Add a view in `api/views/`, serializers in `api/serializers.py`,
   the route in `api/urls.py`, a row in `api/tests/test_access_matrix.py`,
   and run `make openapi`. CI fails if the schema drifts.
6. **UI.** Add the zod schema in `frontend/src/api/schemas.ts`, the method on
   `AthenaApi` (`client.ts`), `HttpApi` (`http.ts`) and `MockApi`, then the
   page or component and its Vitest test.
7. **Docs.** Add the endpoint to `docs/api.md` and the data to
   `docs/data-model.md`.

## Where to read more

[api.md](api.md) covers endpoints, errors and the review order.
[data-model.md](data-model.md) covers the schema, encryption and search.
[frontend.md](frontend.md) covers pages and the API client.
[evaluation.md](evaluation.md) is the latest review of scalability,
security, performance and functionality, with its open items.
