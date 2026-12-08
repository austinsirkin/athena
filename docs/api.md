# Athena REST API

The API is a thin layer over the service functions described in
[data-model.md](data-model.md). Each view parses the request, calls one
service function with the signed-in user, and renders the result. Services do
validation, permission checks, locking, auditing and transactions.

- Base path: `/api/v1/`
- `GET /api/v1/meta` (no sign-in): the app's name and version.
- Schema: [openapi.json](openapi.json), also served at `GET /api/v1/schema`.
  `make openapi` regenerates it; `make lint` fails if it is out of date.
- Bodies: JSON only (`application/json`), except icon uploads
  (`multipart/form-data`, field `image`).
- Identifiers: public ids only (`C…` case, `U…` user, `P…` project, `T…` tag,
  `G…` tag category, `A…` custom field). Database row ids never appear.

## Contents

- [Signing in](#signing-in)
- [Errors](#errors)
- [Who can do what](#who-can-do-what)
- [Endpoints](#endpoints)
- [Records](#records)
- [Concurrency](#concurrency)
- [Security design](#security-design)
- [Code layout](#code-layout)
- [Assumptions and trade-offs](#assumptions-and-trade-offs)

## Signing in

The browser uses a Django session cookie and a CSRF token:

1. `GET /api/v1/auth/csrf` sets the `csrftoken` cookie and returns it.
2. Send that value as the `X-CSRFToken` header on every `POST`, `PUT`,
   `PATCH` and `DELETE`, including sign-up, sign-in and sign-out.
3. `POST /api/v1/auth/signup {email, password, name}` or
   `POST /api/v1/auth/login {email, password}` starts a session. Signing in
   issues a new session id and a new CSRF token, so read the cookie again.
4. `GET /api/v1/auth/me` returns the user, their role and what they may do.
5. `POST /api/v1/auth/logout` ends the session.

The first account ever created becomes an Admin. Every later account starts as
a Reader until an Admin changes its role.

## Errors

Every error has the same body:

```json
{"code": "invalid", "message": "The submitted data is invalid.",
 "field_errors": {"title": ["This field is required."]}}
```

`message` is safe to show to users. `field_errors` appears only for input
errors and is keyed by request field (nested fields use dots, `items.0.name`).

| Status | Codes | Meaning |
|---|---|---|
| 400 | `invalid`, `malformed_request`, `invalid_credentials`, `review_order` | Bad input, bad JSON, wrong email/password, or a step change that skips a review step |
| 401 | `not_authenticated` | Not signed in (or the account was deactivated) |
| 403 | `permission_denied`, `csrf_failed` | Role too low (including approving or reopening a case without being an Admin), or missing/stale CSRF token |
| 404 | `not_found` | No such record, a malformed id, or no such endpoint (any unknown path under `/api/` answers in this shape) |
| 405 | `method_not_allowed` | |
| 409 | `stale_version`, `email_taken`, `duplicate`, `last_admin`, `self_deactivate`, `has_cases`, `exclusive_violation`, `choice_in_use`, `completed_cases`, `conflict` | The request conflicts with current data |
| 415 | `unsupported_media_type` | Not JSON (or not multipart for icons) |
| 429 | `throttled`, `locked_out` | Too many requests or too many failed sign-ins; see `Retry-After` |
| 500 | `server_error` | Unexpected failure; details are logged, never returned |

## Who can do what

The caller's role and active flag are re-read from the database on every
request, and again by the service before any write, so a role change or
deactivation applies on the very next request.

| | Reader | Creator | Admin |
|---|---|---|---|
| Read cases, projects, tags, custom field definitions, public profiles | ✓ | ✓ | ✓ |
| Edit own name, bio and icon | ✓ | ✓ | ✓ |
| Create and update cases, set case tags and custom fields | | ✓ | ✓ |
| Create plain tags | | ✓ | ✓ |
| Delete cases, read the deletion log | | | ✓ |
| Edit any user (except the id), set roles, deactivate | | | ✓ |
| Create, edit, delete projects and membership | | | ✓ |
| Tag categories, review steps, restricted tags, custom field definitions | | | ✓ |
| See other users' email and custom fields, user history, search by email | | | ✓ |
| See admin notes on users | | | ✓ |

Creators create and update cases; only Admins delete them. Deleting is the
one case action that cannot be undone, so it is kept for the role that also
manages configuration.

## Endpoints

| Method and path | Who | Purpose |
|---|---|---|
| `GET auth/csrf` | anyone | CSRF token |
| `POST auth/signup` | anyone | Create an account and sign in |
| `POST auth/login` | anyone | Sign in |
| `POST auth/logout` | anyone | Sign out |
| `GET auth/me` | signed in | Current user and permissions |
| `GET cases?q=&tag=&tag=&project=&assignee=&created_by=&limit=` | signed in | Search as you type: exact id, id prefix, or text in title, description or text custom fields; filters combine; tags must all match |
| `GET cases/recent` | signed in | Dashboard: my 10 most recently updated cases (created by or assigned to me) |
| `GET cases/latest?limit=` | signed in | Cases page before a search: everyone's most recently updated cases (default 25, at most 100) |
| `POST cases` | Creator+ | Create, with optional `project`, `assignee`, `tags`, `attributes`; a review step in `tags` must be its workflow's first step |
| `GET cases/{id}` | signed in | Case with tags, custom fields, `permissions` and `review` (its workflow, current step, next step, `complete`, `next_needs_admin`, and `can_advance` for the viewer; null outside projects) |
| `PATCH cases/{id}` | Creator+ | Any of `title`, `description`, `project`, `assignee`, `attributes`, `tags` (complete set); `expected_version` is required |
| `DELETE cases/{id}?expected_version=` | Admin | Delete; logged in the deletion log, history kept |
| `GET cases/{id}/history` | signed in | Change history, also after deletion |
| `GET cases/deleted` | Admin | Deletion log: case id, who, when |
| `POST cases/{id}/tags {tag}` / `DELETE cases/{id}/tags/{tag}` | Creator+ | Apply or remove one tag; a review step replaces the current step |
| `POST cases/{id}/step {step, expected_version}` | Creator+ (Admin for restricted workflows, and for approving or reopening) | Board drag and drop: put the case at a step of its project's workflow, following the [review order](#review-order). 400 on `step` if the case has no project, the project is archived, the step is retired or from another workflow, or it skips a step (`review_order`); 403 when a non-Admin approves or reopens; 409 `stale_version` if the case changed |
| `GET users?q=&role=&limit=` | signed in | Search by id, name fragment, role; exact email for Admins; empty `q` lists newest |
| `GET users/recent?role=` | signed in | Permissions page: 20 newest users |
| `GET users/{id}` | signed in | Profile (private fields only for self and Admins) |
| `PATCH users/{id}` | self or Admin | `name`, `bio`; Admins also `email`, `notes`, `is_active`, `attributes`, `tags` |
| `PUT users/{id}/role {role}` | Admin | Set Reader, Creator or Admin; the last Admin cannot be demoted |
| `GET/PUT/DELETE users/{id}/avatar` | signed in / self or Admin | 256x256 PNG icon (ETag = version) |
| `GET users/{id}/cases` | signed in | The user's current (assigned) cases |
| `GET users/{id}/history` | Admin | Change history |
| `POST users/{id}/tags` / `DELETE users/{id}/tags/{tag}` | Admin | Tag a user |
| `GET projects?q=&mine=&include_archived=` | signed in | Top-nav list, search, or my projects |
| `POST projects` | Admin | Create; `workflow` (a review workflow's id) is required: it is the type of record every case in the project is. It can be changed on PATCH but never cleared |
| `GET/PATCH/DELETE projects/{id}` | signed in / Admin | Detail with members; edit everything but the id (`expected_version` required on PATCH); delete only when empty |
| `POST/DELETE projects/{id}/members/{user}` | Admin | Membership |
| `GET projects/{id}/board?per_column=` | signed in | Swim lanes: one column per step of the project's workflow, each with its `total` and newest cases (default 50); a leading `step: null` column holds cases with no step of this workflow |
| `GET projects/{id}/history` | signed in | Change history |
| `POST projects/{id}/tags` / `DELETE projects/{id}/tags/{tag}` | Admin | Tag a project |
| `GET tags?q=&applies_to=` | signed in | Tag picker search |
| `POST tags` | Creator+ (Admin for categories) | Create a tag; without `position` it goes after its category's last tag, so steps keep the order they were added in. 409 `completed_cases` if the new step would become a workflow's last step while cases are complete (see [review order](#review-order)) |
| `GET/PATCH tags/{id}` | signed in / Admin | Rename, recolour, reorder, retire, or set `requires_admin` (only Admins move cases into this step). 409 `completed_cases` if a reorder or retire would change which step is last while cases sit on it |
| `GET tag-categories` | signed in | Categories with their tags; `exclusive` categories are review workflows, tags ordered by `position` are the steps |
| `POST tag-categories`, `GET/PATCH tag-categories/{id}` | Admin | Create or reconfigure (`exclusive`, `restricted`, `applies_to_*`) |
| `GET attributes?entity=` | signed in | Custom field definitions |
| `POST attributes`, `GET/PATCH attributes/{id}` | Admin | Define fields (key, type and record type fixed once created) |
| `GET attributes/{id}/usage` | Admin | `{"records": n}`: how many records hold a value for the field |
| `DELETE attributes/{id}?confirm_records=n` | Admin | Remove a field. With no values it is deleted at once. If records hold values, `confirm_records` must equal their count (from `usage`), otherwise 409 `field_in_use` with the count in the message; confirming deletes the values too, each recorded in the record's history. Returns `{"values_deleted": n}`. 400 on `confirm_records` unless it is a whole number |

## Records

The full shapes are in the schema. In short:

- **Case**: `id, title, description, project{id,name}|null,
  assignee{id,name}|null, created_by{id,name}, created_at, updated_by{id,name},
  updated_at, version, tags[], attributes{key: value}`, plus
  `permissions{can_edit, can_delete}` on the detail view.
- **User**: `id, name, bio, role, is_active, date_joined, has_avatar,
  avatar_version, tags[]`, and `email`, `attributes` (self and Admins, else
  null) and `notes` (Admins, else null).
- **Project**: `id, name, description, is_archived, workflow{id,name},
  created_at, updated_at, version, tags[], attributes, members[]` (members on
  the detail view only).
- **Board**: `project{id,name}, workflow{id,name}, columns[{step: Tag|null,
  total, cases[]}]`.
- **Tag**: `id, name, color, description, position, is_active,
  category{id, name, exclusive}|null`.
- **Custom field values**: text, booleans and choices as JSON; numbers as
  exact decimal strings (`"4.5"`); dates and date-times in ISO 8601.

## Review order

Every way a case's step can change (board move, the case form's tag set,
`POST/DELETE cases/{id}/tags`, creating a case with tags) follows the same
rules, in `cases.review`:

- A case starts at the workflow's first step and moves forward one step at a
  time, so it can't reach the last step without passing every review step
  (400 `review_order`, naming the skipped steps). Moving back is allowed.
- The last step is the approval: only an Admin moves a case into it, and
  only an Admin moves a completed case out of it or clears its step (403).
- Admins choose which other steps also need an Admin to move a case into
  (`requires_admin` on the step, editable at any time). The last step always
  needs one, whatever its setting.
- Retired steps are not required.
- Completion is durable: a workflow edit that would change which step is
  last is refused with 409 `completed_cases` while cases sit on the old last
  step (they would be reopened) or the new one (they would be completed
  without an approval). Reopen or move those cases first.

A fresh installation's first sign-up also gets a starter workflow, "Review"
(Triage, Clinical review, Approved), so a project can be created at once.

## Concurrency

Cases and projects carry a `version` that increases on every change. Send the
version you loaded as `expected_version` (required on `PATCH`); if someone
saved in between, the API answers 409 `stale_version` and changes nothing. A `PATCH` that sets fields and
tags is one transaction: if any part fails, nothing is saved.

## Security design

- **Input.** Request bodies must be JSON; unknown fields are rejected, types
  and sizes are checked, and the services clean every string (control
  characters and NUL bytes removed, length capped) before it reaches
  PostgreSQL. All queries are parameterised by the ORM. Output is JSON, so
  markup in user text is data, never HTML.
- **Email as username.** Validated with Django's `EmailValidator`, trimmed,
  domain lower-cased; uniqueness and login use the HMAC blind index, so the
  address itself stays encrypted.
- **Passwords.** Django validators (12+ characters, not common, not numeric,
  not similar to the email or name), capped at 1024 characters, hashed with
  Argon2id. Wrong email, wrong password and deactivated account give the same
  answer, and the hasher runs for unknown emails too, so sign-in does not
  reveal which accounts exist.
- **Brute force.** Per client: sign-in 10/min, sign-up 20/hour, plus global
  anonymous and per-user limits. Per account: 5 failed sign-ins within 15
  minutes lock that email for 15 minutes (counted in PostgreSQL, keyed by the
  email's HMAC, so it holds across pods and stores no PII). Limits are
  configurable (see the README).
- **Sessions.** HttpOnly, Secure, SameSite=Lax cookies; a new session id on
  sign-in (no session fixation); CSRF enforced on every unsafe request,
  including sign-in.
- **Authorization.** Checked at the edge (permission classes) and again in the
  service layer, both against a fresh database read.
- **Privacy.** Email, admin notes and user custom fields are returned only to
  people allowed to see them; non-Admins cannot search users by email.
  Unexpected errors are logged by type and view only (no request bodies).
- **Icons.** Re-encoded to a clean 256x256 PNG, served with
  `Content-Security-Policy: default-src 'none'; sandbox`.

## Code layout

```
backend/api/            the only module that uses DRF (enforced by core/tests/test_boundaries.py)
  urls.py            routes
  views/             one module per resource (plus meta.py); each view calls one service
  serializers.py     request checks and response shapes (also the OpenAPI schema)
  presenters.py      domain objects -> JSON dicts, bulk loaders (no N+1 queries)
  permissions.py     ActiveUser / CreatorOrAbove / AdminOnly / CsrfProtected
  authentication.py  session auth that answers 401 when signed out
  security.py        CSRF enforcement for signed-out endpoints
  errors.py          the shared error shape
  tests/             HTTP tests for every endpoint, role and failure mode
backend/accounts/services/lockout.py   per-account sign-in lockout
```

Service functions added for the API: `cases.services.edit_case` and
`deletion_log`, `projects.services.edit_project`,
`accounts.services.profile.edit_user`, `tagging.services.set_tags`. Each
edit function saves fields, custom fields and the complete tag set in one
transaction.

## Assumptions and trade-offs

- **"Working email address" means a valid address format.** Proving an address
  receives mail needs an email service; `email_verified_at` exists on the user
  for a verification flow later.
- **Sign-up reveals that an email is taken** (409 `email_taken`), as most sign-up
  forms do. Sign-in reveals nothing. Hiding it at sign-up needs email
  verification first.
- **Rate limits use a PostgreSQL cache table** (`athena_cache`) so they hold
  across pods without adding Redis. Each limited request costs one small
  write; swap `CACHES` for Redis at higher traffic.
- **Custom number values are strings** so no precision is lost in JavaScript.
- **Case search needs a query or a filter**; an empty search returns nothing
  rather than every case (`GET cases/latest` lists the newest instead).
- **Case history is readable by every signed-in user**; user history (which
  contains PII) is Admin-only.
