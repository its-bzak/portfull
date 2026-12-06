# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Status page API: serve a project's real data from SQL Server, and switch the status page from sample data to it
**Branch:** `feature/status-page-api` (created from `main` at `744ff92`)
**Status:** Implemented on the branch (2026-12-06): slices 1–6 are committed, not pushed, waiting for the user's review. The user confirmed the decisions below on 2026-12-06.
**Last updated:** 2026-12-06

## Goal

`GET /api/projects/<slug>` returns everything the status page shows, read from SQL Server:
- the project and its status;
- the connected repositories and their CI state;
- milestones, the latest progress note and next steps;
- the newest activity, which the webhook endpoint now stores.

The page loads it instead of `web/demo-data.js`.

Today, webhook deliveries are stored but nobody can see them. This feature connects the pipeline end to end: GitHub → webhook → SQL Server → page. It's on the MVP's critical path (due December 10), and Socket.IO builds on it next: the live feed pushes items in the same shape this API returns.

## Decisions (confirmed by the user on 2026-12-06)

These are settled; implement them as written.

1. **URLs: one page per project, and `/` redirects to the demo.**
   - `/projects/<slug>` serves the status page (`web/index.html`). `index.js` reads the slug from the URL.
   - `/` redirects (302) to `/projects/acme-bakery`, using `seed.DEMO_PROJECT_SLUG`. The demo slug then lives only on the server, not in the JavaScript as well.
   - Static asset URLs are already absolute (`/styles.css`, `/index.js`), so they work under `/projects/…`.
   - Why: the MVP has one project, but V1 has many. A per-project URL costs nothing now and is the shape a shared client link needs.
2. **Sample data only when there is no database.**
   - When the API answers 503 with `"code": "database_not_configured"`, the page renders `demo-data.js` with the "Sample data" tag. This keeps the README's promise that the page runs with no database, Docker or accounts.
   - The page checks the `code`, not just the status. Azure App Service, the chosen host, answers 503 itself when the app is down, and that must show the error state, not sample data.
   - Any other failure shows an error state, never sample data. A client must never see made-up progress presented as theirs.
   - An unknown slug (404) shows "Project not found".
3. **The connection tag says nothing for real data until Socket.IO exists.**
   - Real data is loaded once, so "Live" would be untrue. The tag stays empty, and the Socket.IO feature sets live, reconnecting or offline.
   - The footer ("This page updates automatically…") stays, because Socket.IO is the next feature.
4. **Activity: the newest 50 events across the project's repositories,** newest first. Older history isn't paged in the MVP.
5. **Only client-facing fields leave the server.**
   - Not sent: `github_id`, `full_name`, `source_key`, delivery IDs and internal row IDs. The one exception is the activity `id`, which the live feed will need to avoid showing an event twice.
   - The endpoint is public and has no login (MVP decision), so it returns only what the page shows.

## The response

`GET /api/projects/<slug>` returns 200 with JSON in exactly the shape of `demoProject` in [web/demo-data.js](web/demo-data.js), so [web/render.js](web/render.js) doesn't change:

```json
{
  "slug": "acme-bakery",
  "name": "Acme Bakery",
  "summary": "New website with online ordering",
  "status": "on_track",
  "updatedAt": "2026-12-05T14:35:00Z",
  "repositories": [{ "displayName": "Website", "checks": "passing" }],
  "milestones": [{ "title": "Design", "state": "done" }],
  "latestNote": { "body": "…", "author": "Jordan, your developer", "createdAt": "2026-12-04T11:00:00Z" },
  "nextSteps": [{ "title": "Connect card payments to the ordering form" }],
  "activity": [
    { "id": 42, "kind": "checks_passed", "repository": "Website", "title": "Automated checks passed", "occurredAt": "2026-12-05T14:35:00Z" }
  ]
}
```

Rules:
- **`updatedAt`** is the newest of three times:
  - the newest activity's `occurred_at`;
  - the newest progress note's `created_at`;
  - the project's `created_at`.

  So it's never null. `render.js` throws on a missing or invalid timestamp (`parseTimestamp`), and the schema has no `updated_at` on projects (schema v1 decision).
- **Timestamps** are ISO 8601 in UTC with a `Z`, to the second, for example `2026-12-05T14:35:00Z`. They're read back as aware UTC through `UtcDateTime`.
- **`checks`** is `null` until a repository's CI reports; `render.js` already shows no CI icon then.
- **`latestNote`** is `null` when there are no notes; the page hides the callout.
- **Ordering:**
  - repositories by `display_name`;
  - milestones and next steps by `position`;
  - activity by `occurred_at`, then `id`, newest first.
- **Titles are untrusted text** (PR and issue titles). JSON escaping is enough here, and the page writes them with `textContent`.

Other responses:

| Situation | Status | Body |
|---|---|---|
| Project found | 200 | The project, as above |
| No project with that slug | 404 | `{"error": "project not found"}` |
| `DATABASE_URL` not set | 503 | `{"error": "the database is not configured", "code": "database_not_configured"}` |
| Database error | 500 | `{"error": "database error"}`, logged with the traceback |

## Suggested modules

- **`app/status_page.py`:** everything about turning stored data into the page's data. It has no Flask.
  - `load_status_page(session, slug) -> dict | None` runs the queries: the project by slug; its repositories; milestones; the newest note (a `LIMIT 1` query, not the whole `progress_notes` relationship); next steps; and the newest 50 activity rows joined to their repository's `display_name`. It returns `None` for an unknown slug.
  - `serialize_activity(event, repository_display_name) -> dict` and a `to_json_time(datetime) -> str` helper. The Socket.IO feature reuses them, so the live feed and the API can't drift apart.
- **`app/api.py`:** the blueprint `api`, with a thin `GET /api/projects/<slug>`.
  - It calls `database.get_session()` and `load_status_page()`, and maps the outcomes to the table above.
  - It uses `database.<name>` at call time (CLAUDE.md §11), so tests can patch `get_session()`.
- **`app/app.py`:**
  - register the `api` blueprint;
  - add `/projects/<slug>`, which serves `index.html`;
  - turn `/` into a redirect to the demo project.
- **`web/api.js`:** `fetchProject(slug)`. It returns `{ kind: "project", project }`, `{ kind: "no-database" }` (only for the 503 with `code: "database_not_configured"`), `{ kind: "not-found" }` or `{ kind: "error" }`. Data loading stays out of `render.js` and `index.js` (CLAUDE.md §6).
- **`web/index.js`:**
  - read the slug from `location.pathname` (`/projects/<slug>`), and decode it;
  - call `fetchProject()`;
  - choose real data, sample data with the "Sample data" tag, or an error state.
- **`web/render.js`:** add `renderLoadError(title, message)`.
  - It sets the page heading and summary, and hides the two panes.
  - Like everything in `render.js`, it uses `textContent` only.
  - Error copy for clients: "We couldn't load this project" / "Please try again in a minute." For 404: "Project not found" / "Check the link you were sent."

## Slices (one commit each)

1. **Plan:** this file.
2. **Queries and serialization:** `app/status_page.py`.
   - Tests without a database: serialization from in-memory model objects, `updatedAt`, timestamp format, `latestNote: null`, and the field allowlist.
   - Database tests: queries, ordering, the 50-event limit, and project isolation.
3. **API:** `app/api.py`, registered in `app/app.py`, with route tests both with and without the database.
4. **Page URLs:**
   - `/projects/<slug>` and the redirect from `/`.
   - Update `test_routes.py`, and the fresh-interpreter test in `test_seed.py`, which requests `/`, for the new behavior.
5. **Frontend:** `web/api.js`, `index.js` and `renderLoadError()`. Check it in a real browser (see "Done when").
6. **Docs:**
   - README: tick "Build client-facing project status page". Update "How it works" and "Running locally": the page shows real data with a database, and sample data without one.
   - CLAUDE.md §4: the new modules, and `web/api.js`.
   - `repository.md` and `session_memory.md`.

## Out of scope

The next features, each in its own PR:
- **Socket.IO live feed:** broadcasting stored activity after a webhook commits. This feature only makes `serialize_activity()` reusable.
- **Entering progress notes, milestones and next steps.** There's no editor or CLI yet; only `seed-demo` writes them. That's why "Add plain-English progress and manually maintained next steps" stays unticked on the roadmap.
- **Hosting and deployment,** and the hosted SQL Server. Decided on 2026-12-06: Azure App Service (B1 Linux, running a container) plus Azure SQL Database (Basic). That's the next feature, with its ADR.
- **Paging older activity,** caching and rate limiting.
- **Refreshing "Last updated" and the day headings** while the page stays open (a known UI gap, from the UI skeleton notes).

## Tests

- **Without a database:**
  - `serialize_activity` and `to_json_time`: they emit UTC with `Z`, and they convert other offsets.
  - `updatedAt` takes the newest of activity, note and project, and falls back to `created_at`.
  - The response's top-level keys and the activity keys match the keys `demoProject` uses. Parse `web/demo-data.js` with a regular expression, the way `test_models.py` parses `render.js`.
  - The API answers 503 when `DATABASE_URL` is unset, and builds no engine.
  - `/projects/<anything>` serves the HTML page, and `/` redirects to `/projects/acme-bakery`.
- **With the database** (the rolled-back `session`, with `get_session` patched through the `app_session` fixture):
  - An unknown slug → 404.
  - The seeded project's milestones, note and next steps come back in order.
  - Only the project's own repositories and activity are returned, not another project's.
  - Activity is newest first, cut to 50, and carries the repository's display name.
  - The newest of several notes is returned.
  - `checks: null` until CI reports, then the stored value.
  - No `github_id`, `full_name` or `source_key` appears anywhere in the JSON.
  - End to end in the test client: post a signed webhook for a connected repository, then `GET` the API, and the new activity is first.

## Done when

- [x] `/projects/acme-bakery` shows the seeded milestones, note and next steps, and the activity stored from connected repositories, read from SQL Server.
- [x] A signed delivery sent to the local server appears on the page after a reload.
- [x] With no `DATABASE_URL`, the page still shows the sample data with the "Sample data" tag.
- [x] An unknown slug shows "Project not found". A database failure shows the error state, not sample data.
- [x] `/` redirects to the demo project.
- [x] Every test in "Tests" exists and passes, and `pytest` still passes without Docker.
- [x] Checked in a real browser, at desktop width and at 390 px: no console errors and no horizontal overflow.
- [x] The docs from slice 6 are updated.

## Implementation notes (2026-12-06)

- **Tests:** 252 pass with SQL Server. With `DATABASE_URL` blank, 198 pass and 54 are skipped.
- **Browser check:** headless Chrome over the DevTools protocol, at 1280 and 390 px. The cases:
  - the database;
  - no database (sample data);
  - an unknown slug, and a malformed escape (`/projects/%E0`);
  - a database outage (500);
  - from a stub server: a host's 503 with no code, a 200 that isn't JSON, and data `render.js` can't draw.

  None overflowed or threw. The only console lines were Chrome's network log for the deliberate non-2xx responses, and the page's own `console.error` for the broken stub responses.
- **End to end:** `connect-repo` for `octo-org/website`, then signed push, pull request and CI deliveries to `flask run` with a throwaway secret. After a reload, all three appeared on `/projects/acme-bakery`, with "Website" passing under Parts. The test rows were removed afterwards.
- **Beyond the plan (small UI fixes found in the browser check):**
  - The properties and panes stay hidden until `renderProject()` finishes. So loading shows only the heading, and a render that throws can't leave a half-drawn page.
  - The Parts row is hidden while a project has no connected repository.
  - An empty breadcrumb item no longer leaves a stray "/".
  - When the panes are hidden, the footer drops its top rule, so there's no double line.
- **Known gaps:**
  - During a database outage, the page shows "Loading project…" for about 16 seconds before the error, because of the ODBC driver's 15-second login timeout. Revisit the timeout with the hosting feature.
  - The footer says the page "updates automatically", which is true only once Socket.IO exists.

## Where to find things

- [web/demo-data.js](web/demo-data.js): the response shape, with comments on each field and each activity `kind`.
- [web/render.js](web/render.js):
  - `renderProject()` takes the whole response.
  - `prependActivityItem()` is for the live feed later.
  - `parseTimestamp()` throws on an invalid date.
  - `CONNECTION_STATES` holds the tag states.
- [web/index.js](web/index.js): today it renders `demoProject`, and its comments describe this feature.
- [app/models.py](app/models.py):
  - `Project` and `Repository`, with `display_name` and `checks_state`;
  - `ActivityEvent`, indexed on (`repository_id`, `occurred_at`);
  - `Milestone`, `ProgressNote` and `NextStep`.
- [app/seed.py](app/seed.py): `DEMO_PROJECT_SLUG` and the demo's written progress.
- [app/webhooks.py](app/webhooks.py): the pattern for a thin blueprint, `DatabaseConfigError` → 500 vs 503, and `SQLAlchemyError` handling.
- [app/tests/conftest.py](app/tests/conftest.py): the `session`, `app_session` and `load_payload` fixtures.
- [app/tests/test_webhooks.py](app/tests/test_webhooks.py): `sign()` and `post_delivery()` for the end-to-end test.
- [app/tests/test_models.py](app/tests/test_models.py): `keys_of_render_js_object()`, the pattern for reading keys out of a JS file.

## Gotchas

- **`render.js` throws on a bad timestamp.** Every time the API returns must be a valid ISO string; `updatedAt` especially must never be null.
- **Don't load the whole `progress_notes` relationship** for the latest note. It's ordered oldest first and grows forever, so query the newest one with `LIMIT 1`.
- **Static paths must stay absolute** in `index.html` (`/styles.css`, `/index.js`), or the page breaks under `/projects/<slug>/`.
- **The page route must not need the database.** Serving `index.html` for any slug keeps the page loading without SQL Server. Whether the project exists is the API's answer, not the page route's.
- **Slugs in URLs:** decode with `decodeURIComponent` in JavaScript, and encode with `encodeURIComponent` when building the API URL.
- **A 503 isn't always ours:** App Service and other proxies answer 503 when the app is down. Only the API's `code: "database_not_configured"` means sample data.
- **No pyodbc at import time** (CLAUDE.md §11): `api.py` and `status_page.py` may import SQLAlchemy and `models`, but never build an engine at import.
