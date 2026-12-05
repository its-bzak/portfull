# Session Memory

Current development context for Portfull. Verify against the codebase and Git state before relying on it. Permanent rules live in `CLAUDE.md`.

**Last updated:** 2026-12-05

## Current state

- `main` is at the merge of PR #1 (`docs: move SQL Server and webhooks into the MVP scope`).
- `app/app.py` is a hello-world Flask app with a single `/` route.
- `app/requirements.txt` and `web/index.js` are empty; `web/index.html` and `web/styles.css` have uncommitted starter content.
- `app/tests/` and `docs/` exist as empty directories (Git doesn't track them until they contain files).
- No database, models, migrations, tests, webhook endpoint or Socket.IO code yet.
- Not deployed yet.

## Recent decisions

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

- **MVP deadline:** the README says December 5, 2026; the personal project plan gives Portfull until December 10. Pick one and update the README.
- **Hosting:** where the app and the SQL Server instance will be deployed is not decided yet.
- **Tunnel:** which tunnel to use for local webhook development is not decided yet.

## Housekeeping found

- `README.md` setup says `pip install -r requirements.txt` from the repo root, but the file is at `app/requirements.txt`.
- A virtual environment exists at `app/venv/` (gitignored, never committed), but `CLAUDE.md` says the venv belongs at the repo root as `.venv/`. Recreate it at the root and delete `app/venv/`, then fix `repository.md`, which still lists `app/venv/`.
- `CLAUDE.md` §11 says `docs/`, `app/tests/` and `app/venv/` "don't exist yet". All three now exist on disk, so that note is out of date.
- `.env.example` is missing `GITHUB_WEBHOOK_SECRET`, which `CLAUDE.md` §4 lists as required. Add it when the webhook endpoint is built.

## .gitignore audit (2026-12-05)

- Verified: `.env` and `app/venv/` are ignored and were never committed. Nothing that is tracked should be ignored.
- Changed (uncommitted):
  - Replaced the stale SQLite patterns with SQL Server data and backup files (`*.mdf`, `*.ldf`, `*.ndf`, `*.bak`).
  - Added `desktop.ini`, because the repo is in OneDrive on Windows.
  - Stopped ignoring `.flaskenv`, which Flask expects to be committed.
  - Narrowed `.claude/` to `.claude/settings.local.json`, so shared Claude Code settings can be committed.