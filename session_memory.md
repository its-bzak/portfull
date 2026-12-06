# Session Memory

Current development context for Portfull. Verify against the codebase and Git state before relying on it. Permanent rules live in `CLAUDE.md`.

**Last updated:** 2026-12-06

## Current state

- **Merged into `main`:**
  - The status page skeleton (PR #2).
  - The local SQL Server connection (PR #3).
  - Schema v1 (PR #4, `d7c5fd4`): `app/models.py` (7 tables), the first migration `8b10832b8e63`, `flask seed-demo`, tests and docs.
  - The webhook plan (PR #5, `6fb8b5e`).
  - The webhook endpoint (PR #6, `f8cf34b`). See "Webhook endpoint" below.
  - Then the user's follow-up `19d77bb`, "fix: updated .env.example", merged as `744ff92`. It removed the placeholder secrets and renamed the URL placeholder to `<MSSQL_SA_PASSWORD>`.
  - The status page API (PR #7, `1d066ed`), including the `.env.example` fix: every variable listed, with **empty** values, never placeholders.
- **Branches:**
  - `main` at `1d066ed`. The local `main` was fast-forwarded to `origin/main`.
  - `feature/azure-hosting`: the current feature, **not pushed yet**. `origin/main` is merged into it (`d4e77a8`).
  - `feature/status-page-api` is merged and can be deleted, locally and on origin.
  - `gh` isn't installed, so PRs are opened from a prefilled compare link.
- **Current feature: hosting on Azure, on `feature/azure-hosting`. Done and verified on 2026-12-06; the docs are committed, and the branch waits for the user to push it and open the PR.**
  - **Live:** https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io
  - **Azure Container Apps, not App Service:**
    - The free trial has App Service quota 0 for every tier, it can't request more, and it can't be upgraded until its first billing cycle ends.
    - The user chose Container Apps on 2026-12-06 and asked to keep costs minimal, because this is a résumé project with no revenue.
    - Details in `docs/decisions/0001-host-on-azure-container-apps.md`.
  - **Resources, all in `portfull-rg`, Central US:**
    - environment `portfull-env`: workload profiles, Consumption only;
    - app `portfull`: image `ghcr.io/its-bzak/portfull:4f2e253`, 0.25 vCPU, 0.5 GiB, min = max = 1 replica;
    - Log Analytics `portfull-logs`: 30 days, a 0.1 GB daily cap;
    - the Azure SQL server and database `portfull` (Basic), migrated and seeded, with the `portfull_app` login.
  - **About $10 a month.** The budget alert is $30 a month, at the billing-account scope.
  - **Azure SQL firewall:** only `AllowAllWindowsAzureIps`. `dev-machine` was removed; add it again for migrations, as in `docs/deploy.md`.
  - **`.env.azure`** (gitignored) holds the admin `DATABASE_URL`, `APP_DATABASE_URL`, `APP_GITHUB_WEBHOOK_SECRET` and `APP_SECRET_KEY`. The app's secrets hold the `APP_` values.
  - **The user must:**
    - upgrade the trial to pay-as-you-go after its first billing cycle, about **2027-01-05**, or the demo goes offline;
    - copy `.env.azure` into a password manager.

    `.env` and `.env.azure` sync to OneDrive with the repo.
  - **The SQL server's name is in committed `agent_plan.md` text** (slice 3 results and the URL format), but not in `docs/`. That's low risk with 32-character passwords. The user may want to redact it before pushing.
- **The user's local database is at head and seeded:** `alembic upgrade head` was run, and `flask seed-demo` added the Acme Bakery project. It has no repositories, activity or webhook deliveries: both end-to-end checks removed their test rows.
- **Tests (2026-12-06, `feature/azure-hosting`):** 268 passed with SQL Server running. With `DATABASE_URL` blank, 214 pass and 54 are skipped.
- **Docker Desktop** doesn't start with Windows on this machine. Start it before `docker compose up -d`; on 2026-12-06 it took about a minute to be ready.
- **This machine:**
  - Docker Desktop 4.101.0 is installed per user, in `AppData\Local\Programs\DockerDesktop`.
  - AMD64 processor; ODBC Driver 17 and 18 for SQL Server.
  - A separate SQL Server Express instance (`MSSQL$SQLEXPRESS`) also runs here. It isn't on port 1433, so it doesn't conflict with the container.
- **`app/requirements.txt`** pins Flask 3.1.3, SQLAlchemy 2.1.10, pyodbc 5.5.0, alembic 1.20.1, python-dotenv 1.2.4 and pytest 9.2.0. Python 3.11+ is required.
- **`web/`** is the client status page, at `/projects/<slug>`. It loads the project from `GET /api/projects/<slug>` through `web/api.js`, and shows `demo-data.js` only when the API says no database is configured. `render.js` is DOM-only and exports `prependActivityItem()` and `renderConnectionStatus()` for the future Socket.IO handler.
- **Python environment:** `.venv/` is at the repo root (Python 3.14.2). The old `app/venv/` still exists, unused, and can be deleted.
- **Not built yet:** the backfill and Socket.IO.
- **The user's `.env`** has `DATABASE_URL` and `MSSQL_SA_PASSWORD` set, but no `GITHUB_WEBHOOK_SECRET`. Until it's set, the webhook endpoint answers 500 locally, by design. This was checked with lengths and booleans only.

## Hosting options (presented 2026-12-06; the user chose A, all Azure)

Outcome: A's App Service was blocked by the free trial's quota, so the app runs on Azure Container Apps (see `docs/decisions/0001-host-on-azure-container-apps.md`).

- **Requirements:**
  - The ODBC Driver 18, so a Docker image is needed. It isn't in App Service's built-in Python image.
  - WebSockets.
  - A single always-on process: Flask-SocketIO with one worker.
  - An always-on database. GitHub gives up after 10 s and doesn't redeliver, and an interviewer's first visit must load fast.
- **The free Azure SQL offer doesn't fit the live demo.** It allows 100,000 vCore-seconds and 32 GB a month, but it auto-pauses after 15 minutes idle (fixed). Resuming takes about a minute, and the first connection fails with error 40613.
- **Options:**
  - All Azure: App Service B1 Linux (about $13/month) running a container, plus Azure SQL Basic, 5 DTU and 2 GB (about $5/month).
  - Render Starter ($7/month, Docker) plus Azure SQL Basic. Azure SQL's firewall must then allow Render's outbound IPs.
  - One VM, Hetzner CX23 (2 vCPU, 4 GB, about €6/month), running Docker Compose: the app, SQL Server Express and Caddy for HTTPS. The user would run the operations.
  - Not recommended for the demo: free tiers (Render free or App Service F1, plus free Azure SQL), because of the cold starts.
- **Whatever the host, deployment needs:**
  - a Dockerfile that installs `msodbcsql18`;
  - Flask-SocketIO run under gunicorn with one worker;
  - `alembic upgrade head` on deploy;
  - secrets set as host environment variables;
  - a hosted `DATABASE_URL` without `TrustServerCertificate`.

## Status page API (2026-12-06)

- **Built:**
  - `app/status_page.py`: `load_status_page()`, in the shape of `demoProject`.
  - `app/api.py`: `GET /api/projects/<slug>`.
  - The page routes in `app.py`.
  - `web/api.js`, plus the page states in `index.js` and `renderLoadError()`.
  - The docs.
- **Decisions:** the five in `agent_plan.md`, all confirmed by the user.
- **Small UI fixes beyond the plan, from the browser check:**
  - The properties and panes stay hidden until the render finishes.
  - No Parts row without repositories.
  - No stray breadcrumb "/".
  - No double rule on error pages.
- **How it was checked:**
  - Headless Chrome over the DevTools protocol, using Node 22's built-in WebSocket with no dependencies. The script was in the session scratchpad, not the repo.
  - A stub server faked a host's 503 and broken responses.
- **Known gaps:**
  - A database outage shows "Loading project…" for about 16 s (the ODBC login timeout) before the error. Still open after hosting.
  - The footer's "updates automatically" is only true once Socket.IO exists.
- **Lesson:** `load_dotenv()` with no path searches from the calling script's folder, not the working directory. A script outside the repo must pass `.env`'s path.

## Webhook endpoint (2026-12-06)

- **Built:**
  - `github_events.py`: signatures and translation, pure.
  - `deliveries.py`: `record_delivery()`.
  - `webhooks.py`: the `POST /webhooks/github` blueprint.
  - `repositories.py` and `flask connect-repo`.
  - `database.get_session()`.
  - Payload fixtures in `app/tests/payloads/`, for the placeholder repository `octo-org/website` with ID `9000000000101`.
- **User decisions:**
  - The four in `agent_plan.md`.
  - Plus: "N changes saved" counts only `distinct` commits.
  - Plus: one commit per slice, reviewed at the end, with no push.
- **Refinements Claude proposed and the user approved with the plan** (listed in `agent_plan.md`):
  - Translation happens before the database, and a malformed payload gets 400.
  - Every verified delivery is recorded.
  - An issue close counts only when completed or without a reason.
  - CI from forks is ignored.
  - The event header must be `[a-z0-9_]{1,100}`.
  - Lengths are measured in UTF-16 units.
  - Only the two expected `IntegrityError`s are caught.
  - `connect-repo` also allows `_` in the owner, because Enterprise Managed User logins contain it.
- **Discoveries:**
  - `test_database.py` reloads the `database` module, which replaces `DatabaseConfigError` with a new class. So code must use `database.<name>` at call time, not `from database import`. This is now in CLAUDE.md §11.
  - Don't create `ActivityEvent(repository=...)` before `begin_nested()`. The backref queues it into the flush that runs *before* the savepoint, where a duplicate can't be recovered from. Use `repository_id=`.
  - `GET /webhooks/github` returns 404, not 405: the site-root static route answers every GET.
  - Werkzeug's test client refuses header values containing a newline.
  - Delivery outcomes are logged at INFO, so they show only with `flask run --debug`.
  - GitHub's (octokit) example push payload has `repository.pushed_at` as Unix seconds. That confirms the int handling.
- **Known limitations:**
  - With several workflows in one repository, the last result wins `checks_state`.
  - An out-of-order CI delivery can set `pending` after a result.
  - There's no command to disconnect a repository; `docs/setup.md` gives the SQL.
- **End-to-end check, done:**
  - A signed push to `flask run` (port 5055, throwaway secret) was stored, the same delivery again was a `duplicate`, and a wrong signature got 401.
  - A `workflow_run` set `checks_state` to `passing`.
  - The secret and payload text weren't in the server log.

## Schema v1 (2026-12-06)

- **Tables:**
  - GitHub activity: `projects`, `repositories`, `activity_events`, `webhook_deliveries`.
  - Client communication: `milestones`, `progress_notes`, `next_steps`.
  - `agent_plan.md` lists the columns.
- **Decisions, made by Claude while implementing; the user reviewed and merged them in PR #4:**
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

- **2026-12-06: hosting on Azure Container Apps** (`docs/decisions/0001-host-on-azure-container-apps.md`, `docs/deploy.md`).
  - **Confirmed by the user:**
    - Central US;
    - GHCR, public, with SHA tags;
    - two SQL logins, with migrations from the dev machine;
    - one replica, never zero;
    - SQL firewall "Allow Azure services";
    - Log Analytics with a cap;
    - minimal cost.
  - **Claude's calls:**
    - a named Log Analytics workspace, not an auto-created one;
    - a workload-profiles environment, with Consumption only;
    - secrets set through a temporary YAML file.
  - **Correction:** an environment's virtual network is fixed when it's created, so a private endpoint or NAT gateway later means recreating the environment, and a new URL.
  - **Verified over HTTPS:**
    - the redirect, and the demo from Azure SQL in Chrome at 1280 and 390 px;
    - a signed ping got 200, and a wrong signature got 401;
    - no secrets in the logs or in `~/.azure`.
  - **Learned:**
    - `az containerapp secret set --secrets "@file"` works, and drops a trailing newline;
    - `az monitor log-analytics query` needs an extension, so use `az rest` against `api.loganalytics.io`;
    - system logs only come with `--format json`;
    - `curl.exe` isn't on the PATH of Claude's PowerShell here, so use Python's urllib.
- **2026-12-06: push activity counts only new commits.** "N changes saved" counts commits with `distinct: true`, so merges don't count work again.
- **2026-12-05 — MVP deadline moved to December 10, 2026**, to match the personal project plan. The critical path is the database, the webhook endpoint, Socket.IO and deployment; backfill and polish come after. The database comes before the hello-world deployment, because a static deployment wouldn't test the risky parts (the ODBC driver and WebSockets on the host).
- **2026-12-03 — MVP scope changed (PR #1).** SQL Server, GitHub webhooks and WebSockets (Socket.IO) move into the MVP. The GitHub REST API is used only for a one-time history backfill when a repo is connected.
- **Deferred to V1:** authentication (GitHub OAuth for developers, magic links for clients), AI-generated summaries, multi-client support, automatic webhook registration, and a reconciliation job for missed deliveries.
- **Client view in the MVP** uses manually written progress notes and next steps.
- **Demo:** "Acme Bakery" project backed by 2–3 real GitHub repositories, public with no login. Webhooks are registered manually on the demo repos.

## Next steps (agreed priority, 2026-12-06)

1. **Hosting:** done. The user pushes `feature/azure-hosting` and opens the PR into `main`.
2. **Socket.IO** live feed.
   - Revisit gunicorn's thread count and `simple-websocket`.
   - Deploy a new SHA-tagged image, as in `docs/deploy.md`.
3. **Demo repositories:**
   - Register webhooks on the demo repositories, pointing at `https://<app host>/webhooks/github`, with `APP_GITHUB_WEBHOOK_SECRET`.
   - Connect the repositories (with their GitHub IDs) through `dotenv -f .env.azure run -- flask ... connect-repo`, with a temporary firewall rule.
   - Backfill their history.
4. **README** screenshot and motivation. The demo link is in.

## Open questions

- **Tunnel:** settled. The demo repositories' webhooks point at the deployed URL, so a tunnel is only for local development and isn't on the MVP's critical path.
- **Private endpoint for SQL in V1:** it needs the Container Apps environment recreated in a virtual network, which changes the default URL. Do it before the demo webhooks are registered, or put a custom domain in front.

## Housekeeping found

- Fixed on `feature/ui-skeleton`: the README install path, `repository.md`, and the stale CLAUDE.md §11 notes. `.venv/` was created at the root; deleting `app/venv/` is left to the user.

## .gitignore audit (2026-12-05)

- Verified: `.env` and `app/venv/` are ignored and were never committed. Nothing that is tracked should be ignored.
- Changed (committed in `f8cb636`):
  - Replaced the stale SQLite patterns with SQL Server data and backup files (`*.mdf`, `*.ldf`, `*.ndf`, `*.bak`).
  - Added `desktop.ini`, because the repo is in OneDrive on Windows.
  - Stopped ignoring `.flaskenv`, which Flask expects to be committed.
  - Narrowed `.claude/` to `.claude/settings.local.json`, so shared Claude Code settings can be committed.