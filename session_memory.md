# Session Memory

Current development context for Portfull. Verify against the codebase and Git state before relying on it. Permanent rules live in `CLAUDE.md`.

**Last updated:** 2026-12-05

## Current state

- The client status page skeleton was merged into `main` as PR #2 (`066e074`). Work continues on `feature/database-models`, which was created from that commit.
- **Feature in progress:** run SQL Server locally and connect the app to it (`agent_plan.md`). It's **implemented, verified and committed on `feature/database-models`**, and in review as a pull request into `main`:
  - `compose.yaml` runs SQL Server 2022 plus a one-shot `create-database` step.
  - `app/database.py` provides a lazy engine and `check_connection()`.
  - `app/tests/test_database.py` has 4 unit tests and 1 integration test, which is skipped without `DATABASE_URL`.
  - New `docs/setup.md`.
  - The user's own `.env` now has `MSSQL_SA_PASSWORD` and `DATABASE_URL`, and the `portfull` stack runs on it: `sqlserver` is healthy, `pytest -m database` passes, and the full suite has 9 passed.
  - The SA password was rotated once with `docker compose down -v`, because the first one was shown in a Compose parse error.
  - `docs/setup.md` gained a password generator, an SSMS connection section, and troubleshooting for `Login failed` and doubled quotes in `.env`.
- Docker Desktop 4.101.0 is installed per user (in `AppData\Local\Programs\DockerDesktop`). Engine 29.10.1 runs on linux/amd64 with the WSL 2 backend, and `hello-world` ran. This machine is AMD64 (Intel i7-13700H) and has ODBC Driver 17 and 18 for SQL Server.
- A local **SQL Server Express** instance (`MSSQL$SQLEXPRESS`) is also running on this machine. It doesn't use port 1433, so it doesn't conflict with the container.
- `app/app.py` serves `web/` at the site root (`/` returns `index.html`). `app/requirements.txt` pins Flask 3.1.3, SQLAlchemy 2.1.10, pyodbc 5.5.0, python-dotenv 1.2.4 and pytest 9.2.0. Python 3.11+ is required.
- `web/` is the client status page: two-pane layout, with written progress (milestone stepper, latest note, next steps) on the left and the activity feed on the right. It renders `demo-data.js` until the API exists. `render.js` is DOM-only and exports `prependActivityItem()` and `renderConnectionStatus()` for the future Socket.IO handler.
- `app/tests/test_routes.py` has 4 passing route and MIME tests. `pytest.ini` is at the root and registers the `database` marker.
- `.venv/` is at the repo root (Python 3.14.2). The old `app/venv/` still exists, unused, and can be deleted.
- No models, migrations, webhook endpoint or Socket.IO code yet. Not deployed yet.
- **Next feature:** Schema v1, meaning SQLAlchemy models and the first Alembic migration, on its own branch.
  - Remember SQL Server allows only one NULL in a UNIQUE column. Use a separate `webhook_deliveries` table keyed by `X-GitHub-Delivery` rather than a nullable unique `delivery_id` on events, because backfilled events have no delivery ID.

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

## Next steps (MVP roadmap order)

1. Deploy a working hello-world application.
2. Run SQL Server locally in Docker; provision a hosted instance.
3. Add dependencies; create SQLAlchemy models and the first Alembic migration.
4. Build the webhook endpoint (signature verification, delivery deduplication).
5. Backfill repository history through the GitHub REST API.
6. Live activity feed with Socket.IO.
7. Client-facing status page with manual progress notes and next steps.
8. pytest tests for webhook handling.
9. Configure demo repos, register webhooks, deploy the public demo.
10. README screenshot, demo link and motivation.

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