# Athena data model

This document describes the database schema and the service layer that the
API calls. Everything here runs on PostgreSQL; the tests in each
app's `tests/` folder run against a real PostgreSQL database.

## Contents

- [Overview](#overview)
- [Apps and tables](#apps-and-tables)
- [Identifiers](#identifiers)
- [Roles and permissions](#roles-and-permissions)
- [History and deletion log](#history-and-deletion-log)
- [Tags and workflows](#tags-and-workflows)
- [Custom fields (EAV)](#custom-fields-eav)
- [PII encryption](#pii-encryption)
- [Search](#search)
- [Guarantees enforced by the database](#guarantees-enforced-by-the-database)
- [Service layer for the API](#service-layer-for-the-api)
- [Assumptions and trade-offs](#assumptions-and-trade-offs)

## Overview

```
                 ┌──────────────┐  members  ┌──────────────┐
                 │    User      │◄─────────►│   Project    │
                 │ (PII, enc.)  │           │              │
                 └──┬───────┬───┘           └──────┬───────┘
     assignee /     │       │ avatar 1:1           │ project (optional)
     created_by     │       ▼                      │
                    │  UserAvatar                  │
                    ▼                              ▼
                 ┌──────────────────────────────────────┐
                 │                 Case                 │
                 └──┬──────────────────┬────────────────┘
                    │ tags             │ custom field values
                    ▼                  ▼
            CaseTag ──► Tag ──► TagCategory     CaseAttributeValue ──► AttributeDefinition

  Users and projects have the same tag and custom-field tables (UserTag,
  ProjectTag, UserAttributeValue, ProjectAttributeValue).

  AuditEvent      append-only history of every change to cases, users, projects
  CaseDeletionLog append-only: case id, who deleted it, when
```

## Apps and tables

| App | Table | Purpose |
|---|---|---|
| `accounts` | `athena_user` | Custom user. Email login, role, encrypted PII, blind indexes. |
| | `athena_user_avatar` | 256x256 PNG icon, encrypted, kept apart so lists never load images. |
| | `athena_user_tag`, `athena_user_attribute_value` | Tags and custom fields on users (values encrypted). |
| `projects` | `athena_project`, `athena_project_membership` | Projects and which users belong to them. |
| | `athena_project_tag`, `athena_project_attribute_value` | Tags and custom fields on projects. |
| `cases` | `athena_case` | Cases: title, description, optional project and assignee, who/when created and updated, version. |
| | `athena_case_tag`, `athena_case_attribute_value` | Tags and custom fields on cases. |
| | `athena_case_deletion_log` | One row per deleted case. |
| `tagging` | `athena_tag_category`, `athena_tag` | Admin-defined categories and tags. |
| `attributes` | `athena_attribute_definition` | Admin-defined custom fields for cases, users or projects. |
| `audit` | `athena_audit_event` | Append-only change history. |
| `core` | (no tables) | Ids, text cleaning, encryption, errors, SQL triggers, key rotation commands. |

## Identifiers

Every user-facing record has a `public_id`: a type letter plus ten random
characters of Crockford base32, for example `C7K2M9QX4PA` for a case
(`U` user, `P` project, `T` tag, `G` tag category, `A` custom field). They
are generated from `secrets`, carry 50 bits of randomness, cannot be guessed
or enumerated, and never reveal how many records exist. Integer primary keys
stay inside the database and must never appear in the API.

A `public_id` never changes: the service layer never writes it and a
PostgreSQL trigger rejects any `UPDATE` that tries.

## Roles and permissions

| Action | Reader | Creator | Admin |
|---|---|---|---|
| Read cases, users, projects, tags | ✓ | ✓ | ✓ |
| Create and update cases, set case custom fields | | ✓ | ✓ |
| Create plain tags and apply them to cases | | ✓ | ✓ |
| Move cases forward one review step, or back | | ✓ | ✓ |
| Approve (move into the last step), reopen, enter steps marked "Needs Admin" | | | ✓ |
| Delete cases | | | ✓ |
| Edit any user (except public id), change roles, deactivate | | | ✓ |
| Create and edit projects, membership | | | ✓ |
| Tag categories, review steps, restricted tags, custom field definitions | | | ✓ |
| Edit own name, bio and icon | ✓ | ✓ | ✓ |

- The first account ever registered becomes an Admin; later accounts start
  as Readers. Two simultaneous first sign-ups are serialised with a
  PostgreSQL advisory lock, so exactly one becomes Admin.
- Every service function re-reads the acting user's role and active flag
  from the database before acting (`accounts.permissions.require_role`). A
  demoted or deactivated Admin loses access on their next action even if the
  session still holds an old `User` object.
- The last active Admin cannot be demoted or deactivated, and Admins cannot
  deactivate themselves.
- Users are deactivated, never deleted, so history always points to a real
  person.

## History and deletion log

- `Case` stores `created_by`, `created_at`, `updated_by`, `updated_at` and a
  `version` that increases on every change (fields, tags, custom fields).
- Every change appends an `AuditEvent`: entity type and public id, action
  (`created`, `updated`, `tagged`, `role_changed`, ...), actor, timestamp,
  the entity version after the change and a field-level diff
  (`{"title": {"from": "...", "to": "..."}}`). The diff is encrypted because
  user changes contain PII.
- `update_case` and `update_project` accept `expected_version` (the API
  requires it on every `PATCH`). Pass the version the editor loaded; if
  someone else saved in between, the service raises `Conflict` instead of
  silently overwriting. Projects carry a `version` too; users do not yet.
- Deleting a case removes the case, its tags and its custom field values,
  writes `CaseDeletionLog` (case id, the deleting user and their public id,
  timestamp) and an `AuditEvent`. The case's history stays readable through
  `case_history(public_id)`. The deleting user's name and email are PII and
  are read through the `deleted_by` link rather than copied.

## Tags and workflows

Tags are the foundation of the review workflow.

- A `Tag` has a name, colour, description, position and an optional
  `TagCategory`. Tags without a category are free labels ("Urgent").
- A category can be **exclusive**: a record holds at most one of its tags.
  An exclusive category whose tags are ordered by `position` is a workflow,
  for example "Review" with steps "Triage", "Clinical review", "Approved".
  Admins choose every name and can rename steps at any time. Applying a step
  replaces the current one, and both halves are audited.
- A category can be **restricted** (only Admins create or apply its tags) and
  can be limited to cases, users and/or projects.
- Exclusivity is enforced by PostgreSQL, not only by code: each tagging row
  carries `exclusive_category` when its category is exclusive, and a unique
  constraint on (record, exclusive_category) makes two steps at once
  impossible. Making a category exclusive is refused while any record holds
  two of its tags.
- Tags are retired (`is_active = false`) rather than deleted, so history
  keeps its meaning.

### Projects and their review workflow

Every project has a required `workflow`, which serves as the type of record
each of its cases is: a foreign key (PROTECT) to an
exclusive tag category that applies to cases and has at least one active
step (`projects.workflows.resolve_workflow`). Reusing the tag category rather
than adding a separate workflow table keeps one source of truth for a case's
step: the database's one-tag-per-exclusive-category constraint already
guarantees a case is at one step at a time, and every step change is already
audited as "tag removed / tag added".

- **Board** (`cases.board.project_board`): one column per step in
  `position` order. Retired steps appear only while cases sit in them, and
  cases without a step of this workflow are in a leading "no step" column.
  Each column returns its total and its newest cases, in a fixed number of
  queries however many cases there are.
- **Moving a case** (`cases.workflow.move_case_to_step`): Creator or Admin
  (Admin only if the category is restricted), the case row locked, its
  `expected_version` checked, the step required to be an active step of the
  case's project's workflow. The old step is removed and the new one applied
  in one transaction, version bumped once.
- **Guards** so a project can never be left without a usable workflow: a
  category projects use cannot stop being exclusive or stop applying to cases
  (409 `workflow_in_use`), and its last active step cannot be retired
  (409 `last_step`). Deleting it is blocked by PROTECT.
- **Changing a project's workflow** keeps cases' existing tags; cases whose
  step belongs to the old workflow show in the "no step" column until moved.
- **Migration** (`projects` 0002 to 0004): add the column as nullable, give
  existing projects the first existing review workflow (or create "Review"
  with Triage, Clinical review, Approved if there is none), then make it
  required.

### Review order (`cases.review`)

The workflow's active steps, in `position` order, are the path every case
takes, and the last step means complete (approved):

- **No skipping.** A case starts at the first step and moves forward one
  step at a time, so completion is impossible without passing through every
  review step. Sending a case back to any earlier step is allowed.
- **Approval is an Admin's.** Only an Admin moves a case into the last step,
  and (by the rule above) only from the step before it. Admins can mark any
  other step `requires_admin` (a `Tag` column, editable at any time) so that
  only Admins move cases into it; the last step needs an Admin regardless.
  Only Admins add steps to a workflow (category tags are Admin-only).
- **Reopening is an Admin's.** Only an Admin moves a completed case out of
  the last step or clears its step.
- **Completion is durable.** A case is complete while it sits on the
  workflow's last active step. An edit to the workflow that would change
  which step is last (adding a step after it, reordering, retiring or
  restoring a step) is refused with 409 `completed_cases` while any case
  sits on the old last step (it would be reopened with no record) or on the
  new one (it would be completed without an approval). The Admin reopens or
  moves those cases first, and those moves are in each case's history.
  Renaming, recolouring and reordering the earlier steps are always allowed.

The rules are not tied to the board: `tagging` reports every change of a
record's tag in an exclusive category (apply, remove, the tag set, case
creation, board move) to `tagging.rules` before writing it, inside the same
transaction, and `cases` registers `enforce_review_order` there in
`CasesConfig.ready`. So no path can bypass them, and another module can add
its own rule (for example "a second reviewer must differ from the first")
the same way. Step edits have a matching hook: `tagging` reports any change
to a category's active steps or their order to `tagging.rules.check_order`
after writing it, inside the same transaction, and `cases` registers
`protect_completion` there, so a refused edit is rolled back.

### Starter workflow and demo data

Every project needs a workflow, so a fresh installation would make its
first Admin build one first. Instead, `accounts` runs `on_first_admin` hooks
inside the first sign-up's transaction, and `projects.starter` registers
one that adds "Review" (Triage, Clinical review, Approved) unless a workflow
already exists. It is an ordinary workflow that Admins can rename, extend or
replace. `cases.demo.seed_demo` (`manage.py seed_demo`, `make demo` or
`make local-demo`) adds the project "Demo: Pharmacogenomics" with invented
cases at no step, Triage, Clinical review and Approved, moved through the
normal service functions so they have ordinary history. It needs an Admin
to exist and does nothing the second time. `cases.review.review_status` gives the case page its current
step, next step and whether the viewer may advance it.

## Custom fields (EAV)

Admins add fields to cases, users or projects with `define_attribute`
(key, label, type, options, required). Types: short text, long text, number,
yes/no, date, date-time, choice.

- Values live in one table per record type, so each value has a real foreign
  key, cascades with its record and is indexed per type.
- Case and project values use typed columns (`value_text`, `value_number`,
  `value_bool`, `value_date`, `value_datetime`); a CHECK constraint requires
  exactly one to be set. They can be searched and range-filtered.
- User values are PII and are stored as one encrypted JSON value.
- A field's key, type and record type are fixed once created. Its label,
  help text, options, required flag, order and active flag can change.
  Removing an option still in use is refused.
- Removing a field (`remove_definition`) deletes it at once when no record
  holds a value, so its key can be reused. When records hold values, the
  caller must confirm their exact count (`confirm_records`, shown first by
  `field_usage`); a missing or stale count is a 409 `field_in_use` and
  nothing changes. Confirming deletes the values in the same transaction,
  each with an `attribute_cleared` history event naming the old value. A
  value added meanwhile makes the delete fail and roll back. To hide a field
  but keep its values, set `is_active = false` instead.
- Required fields are enforced when a record is created and when a value is
  cleared; making an existing field required does not backfill old records.

## PII encryption

The rule: encrypt PII and secrets; other data stays plaintext so it can
be searched.

| Data | Stored as |
|---|---|
| Passwords | Argon2id hashes (Django's Argon2 hasher), never encrypted or stored in plain text |
| User email, name, bio, admin notes | Encrypted (`EncryptedTextField`) |
| User icon | Re-encoded to PNG (metadata stripped), then encrypted |
| User custom field values | Encrypted JSON |
| Audit diffs | Encrypted JSON (they can contain any of the above) |
| Cases, projects, tags, custom field definitions, case/project field values | Plaintext (not PII) |

Encryption uses Fernet (AES-128-CBC with HMAC-SHA256, random IV) through
`MultiFernet` over `ATHENA_FIELD_ENCRYPTION_KEYS` (first key encrypts, all
decrypt). Tampered or wrongly keyed data raises an error instead of returning
garbage. Encrypted fields refuse SQL filters such as `email=` or
`icontains`, so code cannot accidentally compare ciphertext.

Encrypted PII is made usable with keyed hashes under the separate
`ATHENA_SEARCH_HMAC_KEY`:

- `email_index`: HMAC-SHA256 of the normalised email. It is unique (no two
  accounts per address, case-insensitively) and is what login looks up.
- `name_search_tokens`: 32-bit HMACs of every 3-character fragment of the
  name plus each word's first one and two characters, in a GIN-indexed
  integer array.

Key operations:

```
python manage.py reencrypt_pii           # after prepending a new encryption key
python manage.py rebuild_blind_indexes   # after changing ATHENA_SEARCH_HMAC_KEY
```

`reencrypt_pii` works in committed batches and can be re-run. The audit table
is append-only; the only change PostgreSQL allows is rewriting the encrypted
diff during this command (it sets `athena.reencrypt` for its own transaction,
and every other column must stay identical).

**Trade-off.** Hashed name fragments let the Permissions page search by part
of a name as the user types, but the database can see which users share
fragments (frequency leakage), though never the names themselves. The
alternative is no fragment search on names (exact email and id only).

## Search

All search inputs are cleaned (`core.text.normalize_search_query`): control
characters removed, whitespace collapsed, length capped, and nothing ever
raises, because the UI calls search on every keystroke. All queries are
parameterised by the ORM; `%` and `_` are matched literally.

**Cases** (`cases.queries.search_cases`): any combination of free text,
tags (all must match), assignee, creator and project.

| Query | Matches | Index |
|---|---|---|
| A full case id | that case, immediately | unique index on `public_id` |
| A case id prefix, `C7K2` | ids starting with it | `public_id` pattern index |
| 1-2 characters | titles starting with them | `UPPER(title) text_pattern_ops` |
| 3+ characters | fragment anywhere in the title, description or any text custom field | trigram GIN indexes on `UPPER(...)` |

Results rank exact id, then id prefix, then title prefix, then the rest,
newest first. Tests check with `EXPLAIN` that each search predicate can use
its index.

**Dashboard**: `recent_cases_for_user(user)` returns the 10 most recently
updated cases the user created or is assigned to (indexes on
`(assignee, updated_at)` and `(created_by, updated_at)`).

**Users** (`accounts.services.queries`): `recent_users()` (20 newest, for the
Permissions page), and `search_users(query, role=...)` by exact public id,
exact email, or name fragment through the hashed tokens. Candidates are then
decrypted and checked, so results are exact.

**Projects and tags**: name fragment search on plaintext with trigram
indexes.

## Guarantees enforced by the database

| Guarantee | Mechanism |
|---|---|
| Public ids never change | `BEFORE UPDATE` trigger on every table with a `public_id` |
| Audit events and deletion log are never edited or deleted | `BEFORE UPDATE OR DELETE` trigger (key rotation may only rewrite the encrypted diff) |
| One account per email, case-insensitively | unique `email_index` |
| Valid roles, valid types, non-empty case titles, positive versions | CHECK constraints |
| One tag per exclusive category per record | unique (record, exclusive_category) |
| Exactly one typed value per custom field value row | CHECK constraint |
| Choice fields have options; other types do not | CHECK constraint |
| Avatars are 256x256 PNG | CHECK constraint |
| People referenced by history cannot be deleted | `ON DELETE PROTECT` foreign keys |

## Service layer for the API

API views should be thin: parse the request, call one service function with
`request.user` as the actor, serialise the result. Services do validation,
permission checks, locking, auditing and transactions, and raise errors from
`core.exceptions`:

| Exception | HTTP | Meaning |
|---|---|---|
| `ValidationFailed` (`field_errors`) | 400 | Bad input; `field_errors` maps field names to messages |
| `PermissionDenied` | 403 | Not signed in, deactivated, or role too low |
| `NotFound` | 404 | Unknown or malformed public id |
| `Conflict` (`code`) | 409 | Duplicate, stale version, last Admin, option in use, ... |

Messages are safe to show to users. Every error has a stable `code`.

| Area | Functions |
|---|---|
| Sign-up and login | `accounts.services.registration.register_user`, `accounts.services.lockout`; Django's `authenticate(username=email, password=...)` works (lookup by blind index) |
| Users | `accounts.services.profile.update_user / edit_user`, `roles.change_role`, `avatars.set_avatar / remove_avatar / get_avatar`, `queries.get_user / recent_users / search_users / find_user_by_email` |
| Cases | `cases.services.create_case / update_case / edit_case / delete_case / deletion_log / get_case / case_detail / case_history`, `cases.queries.search_cases / recent_cases_for_user / current_cases_for_user / latest_cases` |
| Review | `cases.workflow.move_case_to_step`, `cases.review.enforce_review_order / review_status`, `cases.board.project_board` |
| Projects | `projects.services.create_project / update_project / edit_project / delete_project / add_member / remove_member / get_project / search_projects / projects_for_user`, `projects.workflows.resolve_workflow / steps` |
| Tags | `tagging.services.create_category / update_category / list_categories / create_tag / update_tag / apply_tag / remove_tag / set_tags / tags_for / search_tags`, `tagging.rules.register` (step-change rules) |
| Custom fields | `attributes.services.define_attribute / update_definition / definitions_for / set_attributes / read_values / field_usage / remove_definition` |
| History | `audit.services.history(entity_type, public_id)` |

Each function does one thing and takes plain arguments (public ids, dicts),
so it can later move behind a queue or into a serverless function unchanged.

Notes for the API:

- Avatars are served by a view that returns `get_avatar(...).image` with
  `Content-Type: image/png` and `version` as the ETag.
- Accept uploads up to 5 MB; `process_avatar` validates and re-encodes.
- `createsuperuser` is not supported (email is encrypted and has no plain
  column to prompt for). The first sign-up becomes the Admin.

## Assumptions and trade-offs

- **Cases are hard-deleted.** The case row is removed, as the user expects
  from "delete", while its history and the deletion log keep the record that
  it existed. Soft delete would be a small change (a `deleted_at` column and
  a filtered manager) if retention rules require it.
- **Creators may edit any case**, not only their own, as "Creator (read and
  update)" describes. Narrowing to own or project cases is a change in
  `cases.services` only.
- **Case content is plaintext.** It is not PII by the rule above and must
  stay searchable. If case text may contain patient identifiers, the same
  encrypted fields and token search can be applied to it, with the same
  frequency-leakage trade-off.
- **Name search leaks fragment frequency** (see PII encryption).
- **Custom field ranges** (numbers, dates) are indexed for cases and
  projects; encrypted user fields cannot be range-filtered.
