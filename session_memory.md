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
  - Hosting on Azure (PR #8, merged as `4352315`).
  - The live activity feed (PR #9, merged as `2f15ac5`).
  - The Playground (PR #10, merged as `6838182`).
  - Client updates (PR #12, merged as `9052902`), deployed on 2026-12-06.
- **Branches:**
  - `main` at `9052902`, the same as `origin/main` (checked on 2026-12-06 after PR #12's merge). GitHub has no other branches.
  - `docs/record-client-updates-deploy`: merged (PR #13, `5ff8163`), which is where `main` is now.
  - `feature/backfill`: task 2, 6 commits on `main` at `5ff8163`, **not pushed yet**. See "Backfill" below.
  - `feature/client-updates`, `feature/playground`, `feature/live-feed`, `feature/azure-hosting` and `feature/status-page-api` are merged. They're gone from GitHub; the local branches and their stale `origin/` refs can be deleted (`git fetch --prune`).
  - **The GitHub CLI is installed,** logged in as `its-bzak` with the `repo` and `workflow` scopes. It isn't on the PATH of Claude's shells: call `C:\Program Files\GitHub CLI\gh.exe`. PRs can now be opened with `gh pr create`.
- **Task 1, updates from the developer: done.** Merged (PR #12, `9052902`) and deployed on 2026-12-06; see "Client updates" below. Task 2, the backfill, is built and verified locally on `feature/backfill`; see "Backfill" below.
- **Hosting on Azure:**
  - **Live:** https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io
  - **Azure Container Apps, not App Service:**
    - The free trial has App Service quota 0 for every tier, it can't request more, and it can't be upgraded until its first billing cycle ends.
    - The user chose Container Apps on 2026-12-06 and asked to keep costs minimal, because this is a résumé project with no revenue.
    - Details in `docs/decisions/0001-host-on-azure-container-apps.md`.
  - **Resources, all in `portfull-rg`, Central US:**
    - environment `portfull-env`: workload profiles, Consumption only;
    - app `portfull`: image `ghcr.io/its-bzak/portfull:9052902`, revision `portfull--0000003`, 0.25 vCPU, 0.5 GiB, min = max = 1 replica;
      - that image was built from `main` after PR #12's merge;
      - the rollback target is `e28f645`, the Playground's image. Its code runs fine on the new schema: `github_comment_id` is nullable, and it served both projects after the migration;
    - Log Analytics `portfull-logs`: 30 days, a 0.1 GB daily cap;
    - the Azure SQL server and database `portfull` (Basic), migrated and seeded, with the `portfull_app` login.
  - **About $10 a month.** The budget alert is $30 a month, at the billing-account scope.
  - **Azure SQL firewall:** only `AllowAllWindowsAzureIps`. `dev-machine` was removed; add it again for migrations, as in `docs/deploy.md`.
  - **`.env.azure`** (gitignored) holds the admin `DATABASE_URL`, `APP_DATABASE_URL`, `APP_GITHUB_WEBHOOK_SECRET` and `APP_SECRET_KEY`. The app's secrets hold the `APP_` values.
  - **The user must:**
    - upgrade the trial to pay-as-you-go after its first billing cycle, about **2027-01-05**, or the demo goes offline;
    - copy `.env.azure` into a password manager.

    `.env` and `.env.azure` sync to OneDrive with the repo.
  - **The SQL server's name is in Git history:** the hosting feature's `agent_plan.md`, merged in PR #8. It isn't in `docs/` or the current `agent_plan.md`. That's low risk with 32-character passwords.
  - **Azure SQL is at migration `17d92bf0a6bf`** (head, since 2026-12-06), and holds two projects:
    - Acme Bakery, with no repositories;
    - the Playground, with `its-bzak/portfull-playground` connected.

    There's no activity: the test issues' items were removed. `webhook_deliveries` keeps the test run's deliveries, which only serve to recognise redeliveries.

    Both were seeded before the updates list: Acme Bakery has one note by "Jordan, your developer" and four next steps, and the Playground a note and three next steps. Since the deploy, Acme Bakery's note shows as its only update, its next steps aren't shown, and the Playground hides its updates. Task 3 replaces Acme Bakery's seeded note with real `/update` comments.
- **The user's local database is at head (`17d92bf0a6bf`) and seeded with Acme Bakery only,** from the old seed (one note, four next steps):
  - no Playground project;
  - no repositories, activity or webhook deliveries.

  Every end-to-end check removed its test rows.
- **Tests (2026-12-06, `feature/backfill`):** 515 passed with SQL Server running. With `DATABASE_URL` blank, 388 pass and 127 are skipped.
- **This machine's clock is about 1.06 s fast,** and Windows isn't syncing it (`w32tm /query /status`: "Local CMOS Clock"). Times compared with another machine's clock, such as GitHub's `delivered_at`, carry that offset. Fixing it needs an administrator: `w32tm /resync`.
- **Docker Desktop** doesn't start with Windows on this machine. Start it before `docker compose up -d`; on 2026-12-06 it took about a minute to be ready.
- **This machine:**
  - Docker Desktop 4.101.0 is installed per user, in `AppData\Local\Programs\DockerDesktop`.
  - AMD64 processor; ODBC Driver 17 and 18 for SQL Server.
  - A separate SQL Server Express instance (`MSSQL$SQLEXPRESS`) also runs here. It isn't on port 1433, so it doesn't conflict with the container.
- **`app/requirements.txt`** pins:
  - Flask 3.1.3, Flask-SocketIO 5.7.2 and simple-websocket 1.1.0;
  - SQLAlchemy 2.1.10, pyodbc 5.5.0, alembic 1.20.1 and python-dotenv 1.2.4;
  - gunicorn 27.0.1 and pytest 9.2.0.

  Flask-SocketIO brings python-socketio 5.19.0 and python-engineio 4.15.2. Python 3.11+ is required.
- **`web/`** is the client status page, at `/projects/<slug>`.
  - It loads the project from `GET /api/projects/<slug>` through `web/api.js`, and shows `demo-data.js` only when the API says no database is configured.
  - For a real project, `index.js` then subscribes through `web/live.js` and applies each `project-update`: new activity, the repositories' checks, and the whole notes list when it changed.
  - `render.js` is DOM-only.
- **The dev server is `python app/app.py`** (Socket.IO over WebSockets). `flask run` falls back to long-polling.
- **Python environment:** `.venv/` is at the repo root (Python 3.14.2). The old `app/venv/` still exists, unused, and can be deleted.
- **Not built yet:** the backfill.
- **The user's `.env`** has `DATABASE_URL` and `MSSQL_SA_PASSWORD` set, but no `GITHUB_WEBHOOK_SECRET`. Until it's set, the webhook endpoint answers 500 locally, by design. This was checked with lengths and booleans only.

## Backfill (2026-12-06)

- **Built, on `feature/backfill`, one commit per slice:**
  - `8d5182d` the plan (`agent_plan.md`, task 2);
  - `4bb4f8c` `deliveries.apply_translation()`, `record_delivery()`'s storing half, with no change in behaviour;
  - `4358817` `app/github_api.py`: `GitHubClient` over urllib; pagination; requests and redirects only to `https://api.github.com/`; errors that explain the rate limit, 401 and 404; the token never in a message;
  - `616bd93` `backfill.translate_history()` (pure) and the recorded REST responses `app/tests/payloads/rest_*.json`;
  - `55d598a` `fetch_repository()`, `fetch_history()`, `store_history()`, `flask backfill`, and `connect-repo --backfill` with an optional `--github-id`;
  - then the docs: README, `docs/setup.md` (step 7), `docs/deploy.md`, CLAUDE.md, `.env.example`, `repository.md`, this file.
- **User decisions (2026-12-06):** pushes left out; the 50 newest items per repository.
- **Claude's calls, approved with the plan:**
  - the token is optional;
  - the webhook translators are reused, with each REST object wrapped as a webhook payload;
  - `--github-id` is looked up when left out;
  - GitHub is read first, then the database;
  - repositories are matched by GitHub ID.
- **Verified locally (2026-12-06), against real public repositories, without a token:**
  - `connect-repo --backfill` on `its-bzak/portfull`: 24 items, a "Ready for review" and a "Finished and added" for each of the 12 merged PRs. On `its-bzak/portfull-playground`: 20 items, checks passing. 5 requests each.
  - Running it again: 0 new. Odd casing resolved to GitHub's spelling. A missing repository: a clear 404 message.
  - A signed `pull_request` delivery for backfilled PR #13: 200 with `activity: 0`. A new issue: `activity: 1`.
  - Headless Chrome: 7 of 7 checks; 45 items, both repositories, no overflow, no console errors.
  - Everything was removed afterwards: the throwaway project, its rows, the two deliveries and the secret file. The local database is back to Acme Bakery alone.
- **Discoveries:**
  - **Bots count as CI.** The Playground repository's backfill shows 14 "Automated checks passed": its issue bot's GitHub Actions runs on `main`. The webhook translator treats every workflow run on the default branch this way. **Open question for the user:** only count runs started by `push` (or `pull_request`), which would change webhooks too.
  - **The Events API** (since 2025-10-07): a push is `ref`, `head`, `before` and IDs only, kept for 30 days and 300 events.
  - **Flask 3.1's CLI** loads `.env` only for variables not already set (checked in its source), so `.env.azure` wins under `dotenv run`.
  - **The client counts requests,** so the output says how many of the 60 an hour were used.
- **Harnesses (scratchpad, not the repo):**
  - `backfill_e2e.py`: setup, summary and teardown of a throwaway `e2e-backfill-` project;
  - `e2e_webhook.py`: signed deliveries to `serve.py`;
  - `e2e_page.mjs`: the headless Chrome check.
- **Known limits:**
  - pushes before the connection aren't loaded;
  - a draft that became ready gets its "Ready for review" time from when it was opened;
  - a comment deleted on GitHub while the repository was disconnected keeps its note;
  - only an issue's latest close is loaded;
  - CI-heavy repositories fill much of the 50 with checks.

## Client updates (2026-12-06)

- **Built, on `feature/client-updates`, one commit per slice:**
  - `9c550ff` the plan (`agent_plan.md`, task 1), and `b1faa71` the `/init` edits to CLAUDE.md;
  - `203cc38` `progress_notes.github_comment_id`, with a filtered unique index (migration `17d92bf0a6bf`);
  - `b90aaf7` `github_events.py`: `issue_comment` → `DeveloperNote`, plus three payload fixtures;
  - `492ca5c` `deliveries.py`: upsert by comment ID, removal, `DeliveryResult.notes_changed`;
  - `8002bab` the API's `notes` (20 newest) instead of `latestNote` and `nextSteps`, and notes in live updates;
  - `9ac1149` the page: "Updates from your developer", 5 shown then "Show N earlier updates"; the seeds;
  - then the docs: README, `docs/setup.md`, `docs/playground.md`, CLAUDE.md and this file.
- **User decisions (2026-12-06):**
  - the updates replace the note callout and "What's next"; Progress stays seeded, and **GitHub milestones are out of task 1** (moved to "After these" in `agent_plan.md`);
  - the author shown is the commenter's GitHub username;
  - edits and deletions on GitHub follow through live.
- **Claude's calls, approved with the plan:** the label `client-updates`; comments on pull requests ignored; plain text, no Markdown; the labelled issue stays out of Recent activity; the Playground hides the updates; `next_steps` stays in the database, unused, until a later migration.
- **Changed while building:** removal and upsert match the note by comment ID alone (unique across GitHub), not within the project as planned; the note follows its repository's project.
- **Verified locally (headless Chrome, scratchpad harness, 24 live and 10 sample checks):**
  - posting, editing, redelivering, a stranger's comment, markup as text, 8 notes with the toggle kept open across a live redraw, deletion, an edit removing `/update`, a reload matching the live page, 390 px without overflow, and a playground with the section hidden;
  - the server log had the outcomes ("notes changed") and no secret or message text;
  - the sample-mode "failure" is Chrome logging the API's intended 503.
- **Harnesses (scratchpad, not the repo):** `serve.py` (the app on port 5055, no reloader), `updates_fixture.py` (throwaway `e2e-` projects; teardown removes them and the listed deliveries) and `updates_check.mjs` (CDP, signs deliveries with `E2E_SECRET`).
- **Deployed on 2026-12-06:**
  - Azure SQL migrated `6aabfde81023` → `17d92bf0a6bf` behind a temporary `dev-machine` rule, since removed; `alembic check` is clean;
  - then the image `9052902`, as revision `portfull--0000003` (healthy, one replica, no errors in its log);
  - verified: the API sends `notes` and no `nextSteps` or `latestNote`; in headless Chrome both pages go Live; Acme Bakery shows its seeded note as its only update, with no overflow at 390 px; the Playground hides its updates; no console errors.
  - **Scripting gotchas:**
    - `dotenv run` can't find a command given as a relative path (`.venv/Scripts/alembic.exe` gives "Command not found"): put `.venv/Scripts` on `PATH` and call `alembic` by name;
    - once, a connection without a firewall rule reported success; five later probes were all refused, from a single address. Unexplained;
    - Azure SQL's errors name the server and the client's IP: print only SQL error codes.
- **Known limits:**
  - a late `created` delivery can overwrite a newer edit;
  - comments posted before the issue got its label aren't loaded (the backfill can fetch them);
  - removing the label leaves the messages up;
  - removing a repository leaves its notes, which belong to the project.

## The Playground (2026-12-06)

- **Built, on `feature/playground`, one commit per slice:**
  - `08e5dc6` the plan;
  - `5708e83` `projects.is_playground` (migration `6aabfde81023`), `seed_playground_project()` and `flask seed-playground`;
  - `e4cb569` the API: the 24-hour window and the `playground` links;
  - `9758265` the page: "Try it live", no Progress block for a playground, and a live feed trimmed to 50;
  - `e28f645` `app/moderation.py`, `flask list-activity` and `flask remove-activity`;
  - `77957a8` the deployment and latency results in `agent_plan.md`;
  - then the docs: README, `docs/playground.md`, CLAUDE.md, `docs/setup.md`, `docs/deploy.md`, `repository.md` and this file.
- **User decisions (2026-12-06):**
  - a bot closes each issue;
  - Issues events only;
  - the README links both pages, and `/` stays on Acme Bakery;
  - the GitHub side scripted with `gh`;
  - one commit per slice, no push until asked.
- **Live:**
  - **The repository:** `its-bzak/portfull-playground`, GitHub ID 1486242118. It's public, with blank issues, the wiki, projects and discussions off. Its local clone is `../portfull-playground`, and its first commit is `2491128`.
  - **The webhook:** ID 721577616, Issues only.
  - **The interaction limits:** "existing users", **expiring 2027-06-06 20:31 UTC.** Renew them before then (`docs/playground.md`).
- **Measured** (10 real issues, 20 s apart, timed from `gh issue create` returning to the item in the DOM):
  - "Added to the list": p50 1.64 s, p95 2.07 s;
  - "Resolved" (the bot): p50 18.6 s, p95 22.6 s;
  - server time per delivery p50 33 ms. The rest is GitHub's delay before sending.
- **Discoveries:**
  - **Extra deliveries:** GitHub sends an `issues` delivery with the action `status_changed` alongside each open and close, and `deleted` when an issue is deleted. Both are ignored with 200.
  - **The deliveries API** (`repos/…/hooks/<id>/deliveries`) is cursor-paginated: `page=` is an error.
  - **Issue closes:** the key of a "Resolved" item includes `closed_at`, so each close is its own item.
  - **Live updates:** they don't apply the 24-hour window.
  - **Pushing workflow files:** Git Credential Manager's token pushed `.github/workflows/` without a problem.
- **Harnesses (scratchpad, not the repo):**
  - `playground_check.mjs`: the local page check;
  - `playground_latency.mjs`: real issues on the hosted page;
  - `playground_deliveries.py`: GitHub's timings per delivery;
  - `playground_logs.py`: the hosted log, checked for secrets, plus delivery timings;
  - `playground_hook.py`: creates and shows the hook, and sets the limits; the secret goes through stdin;
  - `hosted_playground_check.mjs`;
  - `check_setup_playground.py`: runs `docs/setup.md`'s local Playground section.
- **Known gaps:**
  - Removals don't reach open pages until they reload.
  - Relative times still don't refresh.
  - Old Playground rows aren't pruned.

## Live activity feed (2026-12-06)

- **Built, on `feature/live-feed`, one commit per slice:**
  - `8511c35` the plan;
  - `6cac727` the server: `app/live.py`, `load_live_update()`, publishing after the commit, INFO logging with timings, and `python app/app.py`;
  - `0826735` the browser: the vendored socket.io-client 4.8.4, `web/live.js`, and the `index.js` wiring;
  - `1f4e2f9` a fix that makes a test immune to CRLF;
  - `830cb8f` gunicorn: `--threads 100 --graceful-timeout 10`;
  - `f9071c9` the deployment and latency results;
  - then the docs.
- **User decisions:**
  - the plan in `agent_plan.md`, approved 2026-12-06;
  - **the Playground for the MVP:** a public repository where a recruiter opens an issue and watches it appear live. The GitHub App connect flow stays a V1 possibility, not decided;
  - one commit per slice, no push until asked.
- **Claude's call, found while verifying slice 4:** `--graceful-timeout 10`.
  - With a page open, a stop waited gunicorn's whole default 30 s, because an open WebSocket never finishes. Meanwhile the old replica gets no webhooks.
  - Now a stop takes 10 s and exits cleanly. 10 s is GitHub's webhook timeout, and it's under Container Apps' 30-second grace period.
- **Measured on Azure** (30 signed `issues` deliveries, one second apart, sent from the dev machine to a throwaway project, with its page open in headless Chrome):
  - server time per delivery p50 34 ms, p95 49 ms (Log Analytics);
  - POST response p50 90 ms, p95 107 ms;
  - **POST to the item in the DOM: p50 89 ms, p95 107 ms, max 110 ms;**
  - network round trip p50 52 ms;
  - the page was "Live" 520 ms after navigation;
  - the WebSocket handshake through the ingress returned 101, so the origin check passes behind the proxy;
  - not measured: GitHub's own delay before it sends a webhook. The Playground can measure it with real issues.
- **Measured locally:**
  - `python app/app.py`: a push appeared 35 ms after it was sent.
  - The image under gunicorn: 23 ms, with delivery stored in 14–18 ms.
  - Reconnect and resync work in both.
- **The harnesses are in the session scratchpad, not the repo.** They may be gone in a later session; rewrite them from this description if needed:
  - `live_check.mjs`: the end-to-end check over CDP;
  - `latency.mjs`: the latency check, which reads the webhook secret from `.env.azure` through Node's `util.parseEnv`;
  - `latency_project.py`: creates and deletes the throwaway project, with `TARGET=local` for a dry run;
  - `server_timings.py`: Log Analytics through `az rest`;
  - `scan_local_logs.py`.
- **Discoveries:**
  - The image digest changes on every build, even when every layer is cached, because BuildKit's provenance attestation records timestamps. Compare files or layers, not image IDs.
  - PowerShell 5.1's `Get-Content` reads UTF-8 as ANSI ("Reconnectingâ€¦"); pass `-Encoding UTF8`.
  - `C:/Windows/System32` isn't on this shell's PATH (`taskkill`), as with `curl.exe`.
- **Known gaps, left for the Playground:** the feed's growth on a page left open, and a command to remove an event, are now fixed. Relative times still don't refresh.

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
  - The footer's "updates automatically" was only true once Socket.IO existed. It is now, after the live feed.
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
  - Delivery outcomes are logged at INFO, so at first they showed only with `flask run --debug`. The live feed set `app.logger` to INFO, so they now reach the production logs too.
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

- **2026-12-06: the Playground for the MVP** (built; see "The Playground" above).
  - It's a public repository where a recruiter opens an issue and watches it appear on a status page.
  - The live feed was built so the Playground needs only configuration and a little UI ("Ready for the Playground" in `agent_plan.md`).
  - A GitHub App connect flow is a V1 possibility, not decided.
  - The user wants performance numbers for résumé bullets; the live feed's are above.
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

1. **Live feed:** done and merged (PR #9).
2. **The Playground:** done, merged (PR #10) and deployed as `e28f645`. Renew its interaction limits before **2027-06-06**.
3. **Task 1, developer updates:** done, merged (PR #12) and deployed as `9052902`.
4. **Task 2, the backfill:** built on `feature/backfill`. Next: the user reviews, then push and open the PR. No migration, so a deploy is optional: only `apply_translation()`'s refactor reaches the running app.
5. **Task 3, demo repositories:**
   - Register webhooks on the demo repositories, pointing at `https://<app host>/webhooks/github`, with `APP_GITHUB_WEBHOOK_SECRET`, including **Issue comments**.
   - Create each repository's `client-updates` issue with its label (`docs/setup.md`), and post real `/update` comments.
   - Connect the repositories (with their GitHub IDs) through `dotenv -f .env.azure run -- flask ... connect-repo`, with a temporary firewall rule.
   - Backfill their history.
6. **README** screenshot and motivation. The demo link is in.

## Open questions

- **Which workflow runs count as CI?** Today every GitHub Actions run on the default branch does, bots included (found with the backfill, 2026-12-06). Counting only runs started by `push` or `pull_request` would change the webhook translator too. Decide before task 3, whose demo repositories may have bots.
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