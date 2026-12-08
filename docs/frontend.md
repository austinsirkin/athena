# Athena web app (front end)

React 19 + TypeScript, built with Vite and served by Django under `/static/`.
It talks only to the JSON API described in [api.md](api.md); every role check
in the UI is repeated by the API, which is the authority.

## Contents

- [Running it](#running-it)
- [Pages](#pages)
- [Design](#design)
- [How it is built](#how-it-is-built)
- [Security](#security)
- [Error handling](#error-handling)
- [Accessibility and responsiveness](#accessibility-and-responsiveness)
- [Tests](#tests)
- [Assumptions and trade-offs](#assumptions-and-trade-offs)
- [Not yet done](#not-yet-done)

![Dashboard](screenshots/dashboard.png)

## Running it

```bash
cd frontend
npm ci
npm run dev:mock    # UI with an in-memory API and demo data, no backend needed
npm run dev         # UI against a Django dev server on 127.0.0.1:8000 (/api is proxied)
npm test            # Vitest: unit and component tests
npm run typecheck
npm run build       # production build into dist/, served by Django at /static/
```

Mock mode signs in with `admin@athena.test`, `casey@athena.test` (Creator) or
`riley@athena.test` (Reader), password `athena-demo-password`. Its data lives
in memory, so a full page reload starts fresh.

In the containers the app is built into the `athena_app` image and served at
`https://127.0.0.1/` (see the main [README](../README.md)).

## Pages

| Path | Who | What |
|---|---|---|
| `/login`, `/signup` | anyone | Sign in and create an account (the first account becomes the Admin) |
| `/` | signed in | Dashboard: your 10 most recently updated cases |
| `/cases` | signed in | The 25 most recently updated cases until you search; then search by any combination of text or id, project, tag and assignee |
| `/cases/new` | Creator+ | Create a case: title, description, project, assignee, tags, review step, custom fields |
| `/cases/:id` | signed in | Case page with its review status and next move, tags, custom fields, who/when created and updated, and the full change history |
| `/cases/:id/edit` | Creator+ | Update every field except the id; Admins also see Delete on the case page |
| `/projects`, `/projects/:id` | signed in | Project list and project page: members, tags, fields, its review workflow, and its cases as a swim-lane board; Creators and Admins add existing cases and move cards between steps |
| `/projects/new`, `/projects/:id/edit` | Admin | Create and edit projects, including the required review workflow (the type of record its cases are); Admins manage members on the project page |
| `/users`, `/users/:id` | signed in | People search and profile pages with each person's current cases |
| `/users/:id/edit` | self or Admin | Everyone edits their own name, bio and icon; Admins edit every field except the id (email, notes, active flag, tags, custom fields) |
| `/profile` | signed in | Shortcut to your own profile (the Profile item in the avatar menu) |
| `/admin/permissions` | Admin | 20 newest users, search by id, name fragment, email or permission level, and Reader / Creator / Admin radios per user |
| `/admin/tags` | Admin | Tag categories and review workflows: name the steps, order them, recolour, rename, retire, and tick which steps need an Admin (the last step always does) |
| `/admin/fields` | Admin | Custom fields for cases, users and projects: add, edit, retire and remove |

The layout follows familiar case-management tools: a top bar with the Athena
logo (always back to the dashboard) and the avatar menu (Profile, plus
Permissions for Admins, and Sign out); and a left bar with Create case
(Creator and above only), live case search and navigation, including
Projects.

**Live search.** Each keystroke schedules a query; a 120 ms pause sends it, the
previous request is aborted, and late answers are ignored, so the results
always match the text in the box. The API matches an exact case id, an id
prefix, or text in the title, description and text custom fields. Arrow keys
and Enter pick a result.

**Review workflows.** A tag category marked "Review workflow" holds one tag at
a time per record; its tags are the ordered steps, named by Admins. The case
form shows each workflow as a single select, so a case can't be in two steps.

**Project board.** Every project names one review workflow, and its page
shows the project's cases in one swim lane per step (plus a "No step yet"
lane while some cases have no step of this workflow). Creators and Admins
drag a card to another lane, or use the card's "Move to" menu, which works
from the keyboard and screen readers. The card moves at once; the API then
checks the role, that the step belongs to the project's workflow and that
nobody changed the case meanwhile (`expected_version`). If the API refuses,
the card goes back and the reason is shown; on a version conflict the board
reloads. Every move is in the case's history.

![Project board](screenshots/project-board.png)

**Which steps need an Admin.** On Tags & review steps, each step of a review
workflow has a "Needs Admin" box. A ticked step can only be entered by an
Admin. The last step is the approval and is always ticked and locked. Admins
can change the others at any time.

![Review steps with Needs Admin](screenshots/review-steps-admin.png)

**Review status on the case page.** The case page says where the case is in
its project's workflow ("At "Triage". Next: "Clinical review".", "waiting for
an Admin to approve", "Complete") and offers the next move as one button when
the viewer may make it: "Move to Clinical review" for Creators and Admins,
"Approve (move to Approved)" for Admins only. The API enforces the same
review order on every path (see [api.md](api.md#review-order)); if it refuses
a board move, for example one that skips a step, the card goes back and the
reason is shown.

![Review status on the case page](screenshots/review-status.png)

**Adding cases from the project page.** "Add existing cases" opens a search
(by id or text); Add files a case under the project, or Move here for a case
in another project. It is an ordinary case update with the case's version.

**Removing custom fields.** Remove deletes a field nobody has filled in. For a
field that records hold values for, Remove first shows how many records will
lose a value and asks again ("Delete field and N values"); each record's
history keeps a note of the old value. If the count changes before the Admin
confirms, the page shows the new count and asks again. To hide a field but
keep its values, untick Active; retired fields can be shown again with
"Show retired fields" and reactivated.

![Removing a field that records use](screenshots/remove-field.png)

## Design

The palette comes from aegishealth.com: navy `#00244A`, sky blue `#10A5E7`
and light cyan `#88D2F3`, with Poppins (bundled with the app, not loaded from
a third party). All tokens live in `src/theme/tokens.css`. Text and controls
meet WCAG AA contrast: links use a darker sky (`#0A6E9C`, 5.6:1 on white) and
primary buttons put navy text on sky (5.6:1).

The logo is original: a rounded tile with an "A" peak whose crossbar is a
heartbeat trace. It is an inline SVG (`src/components/Logo.tsx`), so it scales
and follows the theme colours.

## How it is built

```
src/
  api/           schemas.ts (zod), client.ts (AthenaApi interface), http.ts,
                 errors.ts, mock/ (MockApi + demo seed), createApi.ts
  auth/          session context, role helpers, route guards
  components/    form fields, tags, tag picker, custom fields, avatar, feedback
  layout/        app shell, top nav, left nav, live case search
  pages/         one module per page group
  lib/           validation, hooks, formatting
  theme/         design tokens and styles
  test/          render helpers for page tests
```

- **One API interface, two implementations.** Components call `useApi()`,
  which returns an `AthenaApi`. `HttpApi` talks to Django; `MockApi` is an
  in-memory implementation that follows the same documented rules (role
  checks, first sign-up is Admin, last Admin protected, optimistic locking,
  exclusive review steps, restricted categories, required fields, PII
  visibility, empty search returns nothing). `VITE_ATHENA_API=mock` picks the
  mock; the production build uses HTTP and loads the mock code only on demand.
- **Runtime-validated responses.** Every response is parsed with a zod schema
  that mirrors `docs/openapi.json`; TypeScript types are inferred from the
  same schemas, so types and checks can't drift. A response that doesn't
  match becomes a clear error rather than a crash deep in a component.
- **Small, single-purpose functions** (validation, coercion, URL building,
  reorder maths, key generation) are pure and unit-tested on their own.
- **Optimistic concurrency.** Edit forms send the `expected_version` they
  loaded. If someone else saved first, the API answers 409 `stale_version`;
  the form keeps the user's input, explains what happened and offers Reload.
  Deleting a case sends the version too.

## Security

- **Server is authoritative.** The UI hides what a role can't do (Create case,
  Update, Delete, admin pages), and the API refuses it regardless. Admin pages
  are behind a role guard; the Permissions page also re-reads the current
  user from the server before every role change and stops if they are no
  longer an Admin.
- **Sign-in and sign-up.** Email and password are checked on the client for
  format, length (email 254, password 12 to 128), control and bidirectional
  override characters, and common weak patterns, then sent as JSON. The
  server repeats every check and hashes with Argon2id. Failed sign-ins clear
  the password field. The post-login redirect accepts only same-site paths, so
  `?next=//evil.example` goes to the dashboard.
- **Sessions and CSRF.** Session cookie only (HttpOnly, set by Django); the
  CSRF token is read from the cookie on every unsafe request, so rotation at
  sign-in is picked up automatically. No tokens are kept in local storage.
- **No HTML injection.** All user text is rendered by React as text; nothing
  uses `dangerouslySetInnerHTML`. Tests feed `<script>` and `<img onerror>`
  through titles, descriptions, names and tags.
- **Path safety.** Public ids are checked to be alphanumeric before they are
  put in a URL path.
- **Privacy.** Email, admin notes and user custom fields appear only when the
  API returns them (self or Admin). The error boundary logs no user data.
- **Icons.** Only PNG, JPEG or WebP up to 5 MB are uploaded; the server
  re-encodes them to a 256x256 PNG.

## Error handling

Every API call either returns validated data or throws one `ApiError` with a
kind (`network`, `unauthenticated`, `forbidden`, `not_found`, `validation`,
`conflict`, `throttled`, `server`, `invalid_response`), the server's stable
code and its user-safe message. Pages show:

- a spinner while loading, then the data, an empty state, or an error with
  **Try again** (or **Sign in** when the session has ended);
- **Not found** for unknown or malformed ids;
- **Not allowed** for pages above the user's role;
- field errors next to the fields, both from client checks and from the
  server's `field_errors`, with `aria-invalid` set;
- inline confirmation for destructive actions (no browser dialogs);
- an error boundary as the last line of defence, so a render bug shows a
  recovery screen instead of a blank page.

## Accessibility and responsiveness

Labels on every control, hint and error text linked with `aria-describedby`,
a skip link, visible focus rings, a combobox/listbox pattern for live search,
a menu pattern for the avatar menu (Escape and outside-click close it),
role radios grouped per user, and `prefers-reduced-motion` respected. Below
900 px the left bar stacks above the content; below 560 px the wordmark hides
and rows wrap.

## Tests

`npm test` runs about 250 Vitest tests:

| Area | Covers |
|---|---|
| HTTP client | URL building, cookies, CSRF fetch and header, every status code mapping, non-JSON errors, network failures, aborts, invalid JSON, schema mismatches, decimal strings, multipart uploads, project tags after create |
| Mock API | The backend rules it mirrors: first Admin, duplicate email, uniform sign-in failures, role checks per action, stale versions, no-op saves, audit diffs, deletion log, control-character stripping, exclusive and restricted tags, the review order and Admin-only steps, required and typed fields, search ranking and odd input, last Admin, PII visibility, self-service limits, avatars, projects, tags, fields |
| Validation and helpers | Email, password and name rules including injection-style input, roles, safe redirects, formatting, custom-field coercion, tag contrast |
| Pages | Sign-in (redirect back, validation, server errors, throttling, network, off-site next), sign-up (first Admin, every validation, taken email), navigation by role, Create case visibility, avatar menu, logo, no project switcher in the top bar, live search (results, id, keyboard, debounce and abort, stale answers, errors), dashboard (10 newest, empty, retry, expired session), full case create, read, update and delete, stale-version conflict, server field errors, failed delete, not found, XSS, Permissions (20 newest, role change with re-check, demoted actor, last Admin, search, access, retry), tags and review steps (including Needs Admin per step), the review status panel, the project board (lanes, drag and drop, Move to, rollback on refusal), adding cases from the project page, custom fields (including confirming removal of a used field), profiles, admin user editing, avatars, projects and membership |

Page tests render the real routes against `MockApi`, so they exercise the
same code paths the browser does.

`frontend/e2e/real-api.cjs` drives a real browser (Playwright) through the
whole app against the real API and database: sign-up as first Admin, a wrong
password, review workflow and steps, custom fields, a project, creating cases
with tags and fields, the dashboard, live search by text and id prefix,
updating a case to the next review step, an edit conflict from a second tab,
the swim-lane board (dragging, the Move to menu, a skipped step refused), the
case page's review status and Admin approval, confirming removal of a used
custom field,
a second user signing up as Reader and being promoted, the last-Admin guard,
profile and icon upload, deleting a case, and sign-out. `make e2e-browser`
runs it against the kind cluster at https://127.0.0.1 (CI does this on every
pull request); `BASE=http://127.0.0.1:8000 node frontend/e2e/real-api.cjs`
runs it against a fresh dev server. The screenshots in
[docs/screenshots](screenshots) come from that run.

## Assumptions and trade-offs

- **The UI follows the API's role matrix**: Creators create and update cases,
  only Admins delete; users edit their own name, bio and icon.
- **Search waits 120 ms after the last keystroke** rather than sending a
  request for every character. Each pause still queries the database, and
  stale requests are cancelled, which keeps results current without flooding
  the API during fast typing.
- **The Cases page lists the 25 most recent cases** until you search, rather
  than every case; searching narrows it.
- **No project switcher in the top bar.** The left bar's Projects link is the
  single way in.
- **Board lanes show the 50 newest cases each** with the lane's total; older
  ones are found through search.
- **The mock is for development and tests**, not a security boundary.

## Not yet done

- Paging beyond the API's list limits (50 cases per search).
- Client-side cropping before icon upload (the server already re-encodes).
- History lines for a changed project or assignee show the record's id rather
  than its name (the API's diff stores ids).
- Reordering cards within a lane (cards are ordered by last update).
