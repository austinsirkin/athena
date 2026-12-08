# Evaluation: functionality, security, performance, scalability

This is a review of the whole application, covering what was checked, what
was found, what was changed, and what remains open.

## How it was checked

- **Every endpoint was probed against a live server.** A script made 8,400
  requests across all 47 route and method pairs. It used four identities
  (signed out, Reader, Creator, Admin) and sent each route good and malformed
  ids (wrong prefix, 500 characters, NUL bytes, `../`), malformed bodies
  (bad JSON, wrong types, 100,000-character strings, lists where objects
  belong) and hostile query strings (negative, huge and non-numeric limits,
  10,000-character searches).
  - It checked for any 5xx response, any response that wasn't JSON, any
    error that didn't follow `{code, message}`, and any write that a Reader
    or a signed-out user got through.
- **Business rules were checked by hand.** The checks covered:
  - archived projects;
  - promoting yourself or demoting the last Admin;
  - stale and missing versions;
  - control characters, over-long and blank titles, and duplicate tag names;
  - sign-in lockout and avatar type checks;
  - turning a workflow category in use into a non-workflow;
  - deleting a project that still has cases;
  - board and history limits.
- **Query counts were measured** for every list and detail endpoint at two
  data sizes (see `api/tests/test_query_counts.py`).
- **Imports were checked** for module boundaries (see
  `core/tests/test_boundaries.py`).

## Findings and changes

| # | Area | Finding | Change |
|---|---|---|---|
| 1 | Functionality (exercise must-pass) | Nothing stopped a case from being marked complete without review and approval. Any Creator could put a case straight into the last step, from the board, the tag picker, the tag API or when creating it. | New review order in `cases.review`, enforced on every path through the `tagging.rules` hook. A case moves forward one step at a time, only an Admin approves (last step), and only an Admin reopens. The case page shows the status and offers the next move. |
| 2 | Functionality | Creating steps through the API without a `position` gave them all position 0, which ordered them alphabetically ("Approved" before "Triage"). | A new tag goes after its category's last tag unless a position is given. |
| 2b | Security | The real API let Creators add tags to any unrestricted category, which included adding steps to a review workflow. The docs, the UI and the mock API all said category tags were Admin-only. | Only Admins can add tags to a category. Creators can still add free tags. |
| 3 | Data integrity | `PATCH cases/{id}` and `PATCH projects/{id}` accepted edits without `expected_version`, so an API client could silently overwrite someone else's change. | `expected_version` is now required (400 if missing). The UI already sent it. |
| 4 | API consistency | Unknown paths under `/api/` returned an HTML 404 page. | Any unknown path under `/api/` answers with the JSON error shape. |
| 5 | Architecture | `projects.board` imported case models, so `projects` depended on `cases`. Other leaks: `core` imported `accounts` and DRF, `cases` used tagging's private `_check_can_apply`, and two cross-module imports were hidden inside functions to dodge cycles. | The board moved to `cases.board`. The `meta` view moved to `api`, and the blind-index command moved to `accounts`. The check functions became public, and the imports are now explicit. A test enforces the layer map. |
| 6 | Performance | None found. Every list endpoint ran a fixed number of queries. | That is now locked in by a test, so a future N+1 fails CI. |
| 6b | Data integrity | Completion was worked out from the workflow's current steps, so adding a step after the last one, reordering or retiring steps silently reopened approved cases (or completed unapproved ones), with nothing in the case's history. | Workflow edits that would change which step is last are refused (409 `completed_cases`) while cases sit on the old or new last step. Admins reopen or move those cases first, which their history records. |
| 6c | Usability | A fresh installation had no review workflow, so the first Admin had to build one before making a project or a case. | The first sign-up gets a starter "Review" workflow (Triage, Clinical review, Approved), and `make demo` / `make local-demo` add a demo project with cases at every step. |
| 7 | Security | The probe found no 5xx responses, no auth bypass and no Reader writes. Inputs are validated and capped, CSRF is enforced, sign-in lockout works, uploads are type-checked, and the last Admin is protected. | None needed. |

## Scalability

- **App tier.** The app is stateless. Sessions, the rate-limit counters and
  the login lockout all live in PostgreSQL, so pods scale out behind the
  HorizontalPodAutoscaler with no sticky sessions. Gunicorn runs up to 4
  workers with 4 threads each. Connections are reused (`CONN_MAX_AGE` 60)
  with health checks.
- **Database.** Every list is capped (cases 100, board 200 per column), so
  responses stay bounded. Search uses trigram and GIN indexes. The single
  PostgreSQL primary is the limit. The next steps are a read replica for
  search and history, and PgBouncer once pods × workers × threads nears
  `max_connections`.
- **Modules.** Each module talks to the others only through service
  functions, so a module with its own scaling needs (search, history) could
  be split into its own service. The review order relies on one database
  transaction, which is why it is kept as a modular monolith for now.

## Open items (not changed here)

- **Four-eyes approval.** Admins now choose which steps need an Admin, but
  any Admin can approve, including the case's creator or the person who
  moved it to review. A second rule registered
  with `tagging.rules` would enforce "approver differs from reviewer".
- **Archived projects.** Their cases can still be edited (title, fields and
  tags), while board moves are refused. A decision is needed on whether
  archived means read-only.
- **Users have no `version`.** Two Admins editing the same user can
  overwrite each other's change. Adding a version to users, as cases and
  projects have, would close this.
- **Paging.** Lists are capped rather than paged; past 100 matches, a search
  needs refining.
