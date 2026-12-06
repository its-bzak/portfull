# Session Memory

Current development context for Portfull. Verify against the codebase and Git state before relying on it. Permanent rules live in `CLAUDE.md`.

**Last updated:** 2026-12-06

## Current state

- **Merged into `main`:** the status page skeleton (PR #2) and the local SQL Server connection (PR #3, `c95d07a`).
- **Feature in progress:** Schema v1 (`agent_plan.md`) on `feature/schema-v1`, created from `c95d07a`. It's **implemented, verified and committed in five slices; not pushed, no PR yet.**
  - `app/models.py`: 7 tables.
  - `alembic.ini` and `migrations/`: migration `8b10832b8e63`.
  - `app/seed.py`: the `flask seed-demo` command.
  - Tests and docs.
- **The user's local database is at head and seeded:** `alembic upgrade head` was run, and `flask seed-demo` added the Acme Bakery project.
- **Tests:** the full suite has 58 passed with SQL Server running. With `DATABASE_URL` blank, 40 pass and 14 are skipped.
- **Docker Desktop** doesn't start with Windows on this machine. Start it before `docker compose up -d`; on 2026-12-06 it took about a minute to be ready.
- **This machine:**
  - Docker Desktop 4.101.0 is installed per user, in `AppData\Local\Programs\DockerDesktop`.
  - AMD64 processor; ODBC Driver 17 and 18 for SQL Server.
  - A separate SQL Server Express instance (`MSSQL$SQLEXPRESS`) also runs here. It isn't on port 1433, so it doesn't conflict with the container.
- **`app/requirements.txt`** pins Flask 3.1.3, SQLAlchemy 2.1.10, pyodbc 5.5.0, alembic 1.20.1, python-dotenv 1.2.4 and pytest 9.2.0. Python 3.11+ is required.
- **`web/`** is the client status page. It still renders `demo-data.js`; the API that will replace it isn't built. `render.js` is DOM-only and exports `prependActivityItem()` and `renderConnectionStatus()` for the future Socket.IO handler.
- **Python environment:** `.venv/` is at the repo root (Python 3.14.2). The old `app/venv/` still exists, unused, and can be deleted.
- **Not built yet:** the webhook endpoint, the backfill, the API and Socket.IO. Nothing is deployed.

## Schema v1 (2026-12-06)

- **Tables:**
  - GitHub activity: `projects`, `repositories`, `activity_events`, `webhook_deliveries`.
  - Client communication: `milestones`, `progress_notes`, `next_steps`.
  - `agent_plan.md` lists the columns.
- **Decisions, made by Claude while implementing; the user hasn't reviewed them yet:**
  - **Deduplication:** `webhook_deliveries` is keyed by `X-GitHub-Delivery` (`UNIQUEIDENTIFIER`). Activity events also have a natural key, (`repository_id`, `source_key`), so the backfill and webhooks can't store the same event twice. The webhook feature must define the `source_key` format, for example `pull_request:42:merged`, `push:<after sha>` or `issue:17:closed:<closed_at>`. The format must let an issue that's closed, reopened and closed again record both closes.
  - **Titles:** stored already translated into plain English. Changing the wording later doesn't rewrite old events.
  - **Timestamps:** `DATETIMEOFFSET` through `models.UtcDateTime`, which rejects naive datetimes and converts aware ones to UTC.
  - **Repositories:** matched by `github_id`, which survives renames, not by `full_name`. `checks_state` is NULL until CI reports.
  - **Codes:** status, state, kind and checks are `VARCHAR(32)` plus named CHECK constraints. `test_models.py` checks the values against the keys in `web/render.js`.
  - **Constraint names:** a naming convention in `models.py`. The first migration was edited by hand so its CHECK constraint names don't depend on that convention.
  - **No `updated_at` on projects:** the API should work out "last updated" from the newest activity or note.
- **Not in the seed:** repositories and activity. Connecting real repositories, with their GitHub IDs, is part of the backfill feature.
- **Security note for the webhook feature:** `X-GitHub-Delivery` isn't covered by the HMAC signature. A captured signed body replayed with a new delivery ID would pass delivery deduplication; `source_key` is the second line of defence.

## UI skeleton (2026-12-05)

- **Decisions (user):** two-pane layout, status page only (no landing page or notes editor yet), progress shown as a manual milestone stepper, Flask serves `web/`.
- **Implied data model:** project (`status` on_track / needs_attention / paused, set manually), repositories with a client-friendly `displayName` and CI `checks` state, `milestones` (title, state done / in_progress / upcoming), latest note, next steps, and activity (`kind`, plain-English `title`, `occurredAt` in UTC). The `demo-data.js` comments map each activity `kind` to its GitHub event.
- **Translation lives in the backend:** the API should send plain-English activity titles, so the wording can be tested with pytest. The frontend only maps `kind` to an icon and colour.
- **Redesign (user feedback: the first version looked "AI-generated"):**
  - The page now uses a Notion/GitHub style, **light theme only**: a Notion-style title with property rows, a left pane like a Notion doc (progress bar, checklist, gray callout, to-dos) and a GitHub-style activity timeline on the right.
  - The colours are GitHub Primer light tokens in `styles.css`, replacing the original dark violet palette. Dark mode can be added later through the same tokens.
  - Icons are 11 Octicons (v19.33.0, MIT) inlined in `web/icons.js`, so there's no package dependency.
- **Verified in headless Chrome:** desktop and 390 px mobile render with no horizontal overflow, no console errors, live prepend works, and markup in titles renders as literal text.
- **Not done:** "Last updated" and the day headings don't refresh while the page stays open; there is no landing page; there is no way to enter notes or milestones (MVP plan: seed data or a CLI, since there's no auth).

## Recent decisions

- **2026-12-05 — MVP deadline moved to December 10, 2026**, to match the personal project plan. The critical path is the database, the webhook endpoint, Socket.IO and deployment; backfill and polish come after. The database comes before the hello-world deployment, because a static deployment wouldn't test the risky parts (the ODBC driver and WebSockets on the host).
- **2026-12-03 — MVP scope changed (PR #1).** SQL Server, GitHub webhooks and WebSockets (Socket.IO) move into the MVP. The GitHub REST API is used only for a one-time history backfill when a repo is connected.
- **Deferred to V1:** authentication (GitHub OAuth for developers, magic links for clients), AI-generated summaries, multi-client support, automatic webhook registration, and a reconciliation job for missed deliveries.
- **Client view in the MVP** uses manually written progress notes and next steps.
- **Demo:** "Acme Bakery" project backed by 2–3 real GitHub repositories, public with no login. Webhooks are registered manually on the demo repos.

## Next steps (agreed priority, 2026-12-06)

1. **Push `feature/schema-v1` and open a PR into `main`,** when the user asks.
2. **Webhook endpoint:**
   - `POST /webhooks/github`.
   - Signature verification with `hmac.compare_digest` over `request.get_data()`.
   - Delivery deduplication through `webhook_deliveries`.
   - Translation of push, pull request, issue and CI events into `kind` and a plain-English title.
   - Tests for a valid delivery, a missing or invalid signature, a duplicate delivery and each event type.
3. **Hosting:**
   - Choose a host (it must run the ODBC driver and support WebSockets).
   - Provision the hosted SQL Server, run `alembic upgrade head` there, and deploy.
   - Record the decision as the first ADR.
4. **Socket.IO** live feed.
5. **Status page API** replacing `demo-data.js`.
6. **Demo repositories:**
   - Choose a tunnel and register webhooks on the demo repositories.
   - Connect the repositories (with their GitHub IDs) and backfill their history.
7. **README** screenshot, demo link and motivation.

## Open questions

- **Hosting:** where the app and the SQL Server instance will be deployed is not decided yet.
- **Tunnel:** which tunnel to use for local webhook development is not decided yet.

## Housekeeping found

- Fixed on `feature/ui-skeleton`: the README install path, `repository.md`, and the stale CLAUDE.md §11 notes. `.venv/` was created at the root; deleting `app/venv/` is left to the user.

## .gitignore audit (2026-12-05)

- Verified: `.env` and `app/venv/` are ignored and were never committed. Nothing that is tracked should be ignored.
- Changed (committed in `f8cb636`):
  - Replaced the stale SQLite patterns with SQL Server data and backup files (`*.mdf`, `*.ldf`, `*.ndf`, `*.bak`).
  - Added `desktop.ini`, because the repo is in OneDrive on Windows.
  - Stopped ignoring `.flaskenv`, which Flask expects to be committed.
  - Narrowed `.claude/` to `.claude/settings.local.json`, so shared Claude Code settings can be committed.