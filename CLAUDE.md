# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 1. Project Overview

**Project:** Portfull

**Purpose:** A real-time project status dashboard that turns GitHub activity (commits, pull requests, issues, CI status) into a plain-English, client-facing status page. It lets non-technical clients see how their project is progressing without a GitHub account or knowing what a pull request is.

**Target users:**
- Freelance developers and small agencies who want to keep clients informed.
- Their non-technical clients, who view a read-only status page.
- Recruiters and interviewers exploring the public demo (no login).

**Current status:** MVP (in development). The schema, the webhook endpoint, the status page API and the live activity feed (Socket.IO) are built: the page shows real data from SQL Server, and new activity appears without a reload. The app is deployed on Azure Container Apps with Azure SQL Database (`docs/deploy.md`). The Playground is live: issues opened on the public repository `its-bzak/portfull-playground` appear on `/projects/playground` (`docs/playground.md`). The developer's updates for the client are `/update` comments on a GitHub issue labelled `client-updates`; they replaced the seeded note and "What's next" (`docs/setup.md`). The backfill is built: `connect-repo --backfill` and `flask backfill` load a repository's recent history through the REST API (`docs/setup.md`, step 7).

**Primary goals:**
- Turn real GitHub activity into a live, client-facing status page.
- Build the core pipeline on the production architecture from day one: GitHub webhooks → Flask → SQL Server → Socket.IO → browser.
- Document engineering decisions and trade-offs clearly (README, ADRs), since this is also a portfolio project.

## 2. Technology Stack

- **Language:** Python 3.11+ (backend; `datetime.UTC` needs 3.11, the image runs 3.14), JavaScript (frontend)
- **Frontend:** Plain HTML, CSS and JavaScript in `web/`, with the Socket.IO client for live updates. No frontend framework.
- **Backend:** Flask, Flask-SocketIO (threading mode, with simple-websocket); gunicorn (one worker, 100 threads) in the production image
- **Database:** Microsoft SQL Server (local instance in Docker; Azure SQL Database for the hosted demo)
- **ORM:** SQLAlchemy, with Alembic for migrations (SQL Server driver: pyodbc + Microsoft ODBC Driver for SQL Server)
- **Package manager:** pip with a virtual environment (`.venv`)
- **Testing:** pytest
- **Infrastructure:** Docker for local SQL Server and for the app's production image (`Dockerfile`); Azure Container Apps runs that image, pulled from GHCR (`docs/deploy.md`); a tunnel to forward GitHub webhooks to a local server; GitHub Actions CI planned for V1

Use the existing technology stack unless explicitly instructed otherwise.
Do not introduce new dependencies without evaluating whether they are necessary.

## 3. Architecture

Portfull is event-driven. GitHub pushes activity to Portfull through webhooks, Portfull stores it in SQL Server, and Socket.IO pushes it to every browser viewing that project. When a repository is connected, its recent history is loaded once through the GitHub REST API, because webhooks only report new events.

```text
GitHub ──webhooks──► Flask Backend ◄──REST API (one-time backfill)── GitHub
                          │
                          │  verify signature, dedupe by delivery ID
                          V
                     SQL Server ──► Socket.IO ──► Client Dashboard
```

Key architectural principles:
- Build the parts that define the product (SQL Server, webhooks, live updates) properly from day one; defer the parts that don't (auth, AI summaries).
- Never trust a webhook until its signature is verified; process every delivery idempotently.
- Keep raw technical activity (events) separate from client-facing communication (progress notes, next steps).

Important architectural decisions:
- **SQL Server from day one** — it is the production database (and matches the target employer's stack), so no throwaway SQLite migration later.
- **Webhooks, not polling** — real-time updates are the product; polling would only approximate them and burn API rate limits. REST is used only for the one-time backfill (and a reconciliation job in V1).
- **No authentication in the MVP** — the public demo must be explorable instantly. GitHub OAuth (developers) and magic links (clients) arrive in V1.
- **Developer updates written on GitHub** — `/update` comments, delivered by the same signed webhooks, so no login is needed. Milestones are still seeded by hand. AI-generated summaries are a V1 exploration, not a dependency.

How a webhook delivery reaches an open page:
1. `webhooks.py` refuses everything while `GITHUB_WEBHOOK_SECRET` is empty (500), verifies the signature over the raw body, validates the headers, and only then parses the JSON.
2. `github_events.translate_event()` (pure: no Flask, no database) turns the supported events, `push`, `pull_request`, `issues`, `issue_comment` and `workflow_run` (`_TRANSLATORS`), into a `Translation`: activity with a plain-English title, a `kind` and a `source_key`, a `checks_state`, a developer's note to write (a `DeveloperNote`, from an `/update` comment) or a comment whose note to remove, or a reason to ignore it. A malformed payload gets 400 before anything is stored. Titles are stored already translated, so changing the wording doesn't rewrite old activity.
3. `deliveries.record_delivery()` deduplicates twice, in savepoints inside the route's transaction: by delivery ID (the primary key of `webhook_deliveries`), then by `(repository_id, source_key)` on `activity_events`. The second check catches a replayed body sent with a new delivery ID, and keeps the backfill and webhooks from storing the same event twice. Notes are written or removed by GitHub comment ID (`progress_notes.github_comment_id`), and `DeliveryResult.notes_changed` says so. Ignored deliveries and those from unconnected repositories are still recorded, and get 200.
4. The route commits, then `live.publish_delivery()` emits `project-update` to the room `project:<slug>`, built by `status_page.load_live_update()`. When the notes changed, the update holds all of them (`notes`), so an edit or a removal needs no merging.
5. In the browser, `index.js` loads `GET /api/projects/<slug>` through `api.js` and subscribes through `live.js`. It merges each update's activity by `id`, redraws the notes when the update has them, and after a reconnect reloads the whole project. `render.js` draws it.

How the backfill (`flask backfill`, `connect-repo --backfill`) fills the same tables:
1. `backfill.fetch_repository()` and `fetch_history()` read GitHub through `github_api.GitHubClient` (urllib; `GITHUB_TOKEN` optional): about 6 requests, all before the database is written, so a GitHub error changes nothing.
2. `translate_history()` (pure) wraps each REST object (issue, pull request, workflow run, `/update` comment) in a webhook-shaped payload and calls `translate_event()`, so the titles, `source_key`s and rules are the webhooks' own. It keeps the `ACTIVITY_LIMIT` newest, every note, and the checks state the newest run left. Pushes aren't backfilled.
3. `store_history()` stores them with `deliveries.apply_translation()`, `record_delivery()`'s storing half, with no delivery ID. It doesn't publish: open pages see it when they reload.

Contracts between the backend and `web/`:
- Code values in `models.py` must equal the keys of their objects in `web/render.js`: `PROJECT_STATUSES`, `CHECKS_STATES` (`CHECK_STATES` in `render.js`), `MILESTONE_STATES` (`MILESTONE_STATE_TEXT`) and `ACTIVITY_KINDS` (`test_models.py`).
- `load_status_page()` returns the keys `demoProject` uses in `web/demo-data.js` (`test_status_page.py`).
- `ACTIVITY_LIMIT = 50` appears in both `status_page.py` and `web/index.js`, and no test compares them.
- A new activity kind touches `models.ACTIVITY_KINDS`, a hand-written migration for its CHECK constraint (§11), a translator in `github_events.py`, `ACTIVITY_KINDS` in `render.js`, and a payload in `app/tests/payloads/`.
- The backfill reuses the translators, so a change in `github_events.py` changes what it stores too. `test_backfill.py` checks that each webhook fixture's object gets the same key, title and time both ways; a new event needs a REST recording and a case there.

## 4. Project Structure

```text
portfull/
├── app/                  # Flask backend
│   ├── app.py            # Flask entry point; web/ at the site root, /projects/<slug> (/ redirects to the demo); `seed-demo`, `seed-playground`, `connect-repo`, `backfill`, `list-activity`, `remove-activity`; `python app/app.py` runs it with Socket.IO
│   ├── database.py       # SQLAlchemy engine from DATABASE_URL (lazy), get_session(), check_connection()
│   ├── models.py         # SQLAlchemy models (schema), UtcDateTime, naming convention
│   ├── github_events.py  # Webhook signatures; event → plain-English activity, /update comment → developer note (no Flask, no database)
│   ├── deliveries.py     # record_delivery(): delivery dedup, activity storage, checks_state
│   ├── webhooks.py       # Blueprint: POST /webhooks/github
│   ├── status_page.py    # load_status_page(): a project's page data, shaped like web/demo-data.js (a playground: 24 hours, its links); load_live_update()
│   ├── live.py           # Socket.IO: a room per project (project:<slug>); publish_delivery() after a stored delivery
│   ├── api.py            # Blueprint: GET /api/projects/<slug> (404, 500, 503 with code database_not_configured)
│   ├── repositories.py   # connect_repository() for `flask connect-repo`
│   ├── github_api.py     # GitHubClient: GitHub's REST API over urllib; pagination, errors, the token only to api.github.com
│   ├── backfill.py       # fetch_repository(), fetch_history(), translate_history() (pure), store_history()
│   ├── moderation.py     # list_activity(), remove_activity(), describe(), printable() for `list-activity` and `remove-activity`
│   ├── seed.py           # The Acme Bakery demo project (milestones, notes worded as demo-data.js) and the Playground
│   ├── requirements.txt  # Python dependencies (runtime and test)
│   └── tests/            # pytest tests; conftest.py loads .env, database fixtures
│       └── payloads/     # Trimmed GitHub webhook payloads, and recorded REST responses (rest_*.json); placeholder repo octo-org/website
├── docs/
│   ├── setup.md          # Local SQL Server in Docker, ODBC driver, troubleshooting
│   ├── deploy.md         # Azure: deploy, roll back, migrations, secrets, logs, costs, first-time setup
│   ├── playground.md     # The Playground: its repository, bot, webhook, moderation, renewing its limits
│   └── decisions/        # Architecture decision records (0001: hosting on Azure Container Apps)
├── web/                  # Frontend: static files served by Flask
│   ├── index.html        # Client status page markup
│   ├── index.js          # Entry module: reads the slug, picks real data, sample data or an error state; applies live updates
│   ├── api.js            # fetchProject(): GET /api/projects/<slug>, as project / no-database / not-found / error
│   ├── live.js           # subscribeToProject(): Socket.IO only (no DOM); reports live / reconnecting / offline
│   ├── render.js         # DOM rendering only (no data loading, no sockets)
│   ├── icons.js          # A few Octicons as inline SVG path data (MIT, vendored)
│   ├── demo-data.js      # Sample Acme Bakery data, shaped like the API; shown only without a database
│   ├── styles.css        # Design tokens (GitHub Primer light) and component styles
│   ├── favicon.svg
│   └── vendor/           # socket.io-client 4.8.4's ES module build (MIT); README.md: source, integrity, how to update
├── migrations/           # Alembic: env.py (reads DATABASE_URL via database.py), versions/
├── alembic.ini           # Alembic config; no database URL in it
├── compose.yaml          # Local SQL Server 2022 + one-shot create-database step
├── Dockerfile            # Production image: Python, ODBC Driver 18, gunicorn (1 worker, 100 threads) on port 8000, non-root
├── .dockerignore         # Allow-list: only app/ (without tests) and web/; never .env
├── pytest.ini            # Test paths; puts app/ on sys.path; `database` marker
├── .env.example          # Required environment variables (no real values)
├── repository.md         # Repository layout notes
├── README.md             # Product overview, roadmap, design decisions
├── CLAUDE.md             # This file: permanent project rules
├── agent_plan.md         # Goal, scope and definition of done for the feature in progress
└── session_memory.md     # Current development context between sessions
```

Planned, not yet created: `docs/architecture.md`.

Outside this repository: the Playground's repository, `its-bzak/portfull-playground`, cloned beside this one in `../portfull-playground`. It holds the issue template and the bot that closes issues, and no code.

Important files:
- `app/app.py` - Flask application entry point
- `README.md` - Source of truth for MVP/V1 scope, roadmap and trade-offs
- `.env.example` - Every environment variable the app needs: `GITHUB_TOKEN`, `GITHUB_WEBHOOK_SECRET`, `DATABASE_URL`, `MSSQL_SA_PASSWORD`, `SECRET_KEY`

## 5. Development Commands

```bash
# Install dependencies
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1; Git Bash: source .venv/Scripts/activate
pip install -r app/requirements.txt

# Start the local SQL Server (needs .env; see docs/setup.md)
docker compose up -d          # stop with: docker compose down (keeps data)

# Database schema and demo data (from the repo root)
alembic upgrade head                              # apply migrations
alembic revision --autogenerate -m "add x to y"   # draft a migration; always review it
alembic check                                     # models and database match?
flask --app app/app.py seed-demo                  # add the Acme Bakery demo project
flask --app app/app.py connect-repo OWNER/NAME --github-id ID --display-name "Website"
                                                  # connect a repo (--project defaults to acme-bakery)
flask --app app/app.py connect-repo OWNER/NAME --display-name "Website" --backfill
                                                  # look the ID up on GitHub, connect, and load its history
flask --app app/app.py backfill OWNER/NAME        # load a connected repo's recent history (safe to run again)
flask --app app/app.py seed-playground            # add the Playground project
flask --app app/app.py list-activity              # recent activity with IDs (--project playground, --hours 24 by default)
flask --app app/app.py remove-activity ID ID      # remove those items: all, or none if an ID is unknown

# Start development server (http://127.0.0.1:5000, debug, Socket.IO over WebSockets; loads .env)
python app/app.py
# `flask --app app/app.py run --debug` also works, but has no WebSockets: Socket.IO falls back to long-polling

# Build
# No build step for the frontend (static files). The Docker image is for deployment:
docker build -t portfull .
docker run --rm -p 127.0.0.1:8000:8000 portfull   # http://127.0.0.1:8000; sample data without DATABASE_URL

# Deploy to Azure (details in docs/deploy.md). Tag with the commit's short SHA, never latest.
docker build -t ghcr.io/its-bzak/portfull:<sha> .
docker push ghcr.io/its-bzak/portfull:<sha>
az containerapp update -n portfull -g portfull-rg --image ghcr.io/its-bzak/portfull:<sha>
dotenv -f .env.azure run -- alembic upgrade head  # hosted migrations: before the deploy, with a firewall rule for your IP
dotenv -f .env.azure run -- flask --app app/app.py list-activity   # hosted moderation, the same way (docs/playground.md)

# Run tests
pytest            # from the repo root; config in pytest.ini
pytest -m database   # only the tests that need SQL Server (skipped without DATABASE_URL)
pytest app/tests/test_webhooks.py                                          # one file
pytest app/tests/test_webhooks.py::test_redelivery_is_a_duplicate          # one test
pytest -k signature                                                        # tests whose names match

# Run linting
# Not configured yet

# Type checking
# Not configured yet
```

Prefer targeted tests during development. Run the relevant full validation suite before completing substantial changes.

## 6. Coding Standards

- Follow the existing conventions in the codebase.
- Prefer simple, readable, maintainable implementations.
- Use descriptive variable and function names.
- Avoid unnecessary abstractions and premature optimization.
- Keep functions and modules focused.
- Handle errors explicitly.
- Avoid duplicating existing functionality.
- Add comments to explain why, not merely what.
- Do not silently swallow errors.
- Maintain backward compatibility unless instructed otherwise.

Python and Flask conventions:
- Follow PEP 8; use type hints on new functions.
- Read configuration from environment variables, never from hardcoded values.
- Keep route handlers thin: put GitHub, database and Socket.IO logic in separate modules.
- Store all timestamps in UTC.

JavaScript conventions:
- Plain ES modules, no framework or build step.
- Keep DOM rendering separate from Socket.IO event handling.
- Write data into the DOM with `textContent`, never `innerHTML`: text from GitHub (PR titles, commit messages) is untrusted.

## 7. Development Principles

When implementing changes:

1. Understand the existing implementation before modifying it.
2. Inspect related files and dependencies.
3. Identify potential side effects.
4. Prefer minimal changes over unnecessary refactoring.
5. Follow existing architectural patterns.
6. Avoid unrelated changes.
7. Explain significant design decisions.
8. Update documentation when behavior or architecture changes.

For complex tasks:
- Explore before implementing.
- Present a plan before making substantial architectural changes.
- Identify assumptions and ask questions when requirements are unclear.
- Break large tasks into smaller, verifiable steps.

## 8. Testing Requirements

- Write tests for new functionality.
- Update tests when existing behavior changes.
- Test edge cases and failure scenarios.
- Do not modify tests simply to make failing code pass.
- Do not claim tests passed unless they were actually executed.
- Report tests that could not be run.

Webhook handling must be tested for at least: a valid delivery, a missing or invalid signature, a duplicate delivery ID, and each supported event type (`push`, `pull_request`, `issues`, `issue_comment`, `workflow_run`). Payload fixtures live in `app/tests/payloads/` and use the placeholder repository `octo-org/website` (ID `9000000000101`); load them with the `load_payload` fixture.

The backfill's tests use recorded REST responses (`rest_*.json`, the same repository). No test reaches GitHub: the autouse `github_is_unreachable` fixture in `conftest.py` fails any real request, and the `github` fixture (`FakeGitHub`) answers code that builds its own client, such as the CLI, from the recordings.

## 9. Git Conventions

- Do not overwrite unrelated user changes.
- Do not force-push unless explicitly authorized.
- Do not commit secrets or credentials.
- Use descriptive commit messages.
- Keep commits focused on one logical change.
- Do not commit or push unless requested.

Commit messages use a type prefix: `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`. Work on a branch and open a pull request into `main`; never commit directly to `main`.

## 10. Important Constraints

**Never:**
- Store or act on a webhook payload before its `X-Hub-Signature-256` signature is verified.
- Replace webhooks with polling, or SQL Server with another database, without explicit approval.
- Change the database schema by hand; every schema change goes through an Alembic migration.
- Add MVP-out-of-scope features (authentication, AI summaries, multi-client support) unless asked.

**Always:**
- Verify webhook signatures against the raw request body using a constant-time comparison (`hmac.compare_digest`).
- Deduplicate webhook deliveries by the `X-GitHub-Delivery` ID (primary key of `webhook_deliveries`).
- Add any new environment variable to `.env.example` and the README configuration table.
- Update the README (and the relevant ADR) when scope, architecture or setup changes.

Security:
- Never expose API keys, passwords, tokens, or secrets.
- Never hardcode credentials.
- Validate untrusted inputs.
- Follow existing authentication and authorization patterns.

## 11. Known Issues and Gotchas

- **Virtual environment:** it belongs at the repo root as `.venv/` (gitignored). An older `app/venv/` may exist locally; it is unused and can be deleted.
- **The frontend needs a server:** `web/` uses ES modules, which browsers won't load from `file://`. View the page through Flask. Module scripts must be served as `text/javascript`; on Windows the registry can map `.js` to `text/plain`, so `app/tests/test_routes.py` guards the MIME type.
- **Sample data only for the API's own "no database" answer:** the page shows `demo-data.js` only for a 503 with `code: "database_not_configured"`. A host's proxy can answer 503 itself while the app is down or starting, and every other failure must show the error state: a client must never see sample data as their project. Static paths in `index.html` stay absolute (`/index.js`), because the page is served at `/projects/<slug>`.
- **Webhook signatures** must be computed over the raw body (`request.get_data()`), not re-serialized JSON, or verification fails.
- **GitHub expects a fast webhook response** (within about 10 seconds) and does not automatically redeliver failed deliveries. Respond quickly, and rely on the V1 reconciliation job to recover missed events.
- **Start the dev server with `python app/app.py`,** which calls `socketio.run(app)`. `flask run`'s server has no WebSocket support, so Socket.IO falls back to long-polling there. `python app/app.py` loads `.env` by path (`REPO_ROOT / ".env"`): `load_dotenv()` with no path searches from the calling script's folder, which is `app/`.
- **Publish live updates only after the commit:** `live.publish_delivery()` runs after `session.commit()`. Published earlier, a page could show an event that a rollback then undid. Publishing must never fail the delivery, which is already stored: it logs and returns.
- **Emit from HTTP routes with `socketio.emit(..., to=room)`,** not `flask_socketio.emit`, which needs a Socket.IO event context.
- **Live update payloads come from the API's serializers** (`serialize_activity()`, `serialize_repository()` in `status_page.py`), so the update and `GET /api/projects/<slug>` can't drift. `test_live.py` compares them.
- **Each open status page holds a gunicorn thread** (`--threads 100`, about 95 pages). An open WebSocket never finishes, so a stop or deploy waits out gunicorn's `--graceful-timeout`, set to 10 s. Keep it below Container Apps' 30-second grace period; `test_container.py` checks both settings.
- **Threading mode is deliberate:** `SocketIO(async_mode="threading")`. pyodbc blocks in C, so gevent or eventlet couldn't make database calls cooperative.
- **The vendored Socket.IO client** (`web/vendor/`) must stay on a major version that matches python-socketio (JS client 4.x for python-socketio 5.x). To update it, follow `web/vendor/README.md`.
- **SQL Server driver:** pyodbc needs the Microsoft ODBC Driver for SQL Server installed on the machine; use `NVARCHAR` for text from GitHub (names, commit messages) so non-ASCII characters survive.
- **pyodbc only loads with an ODBC driver manager:** on macOS and Linux it needs unixODBC. So importing the app must not load pyodbc, and the app must start and serve the status page without `DATABASE_URL`. Importing `database`, `models` and SQLAlchemy at module level is fine: only `database.get_engine()` loads pyodbc, on its first call. `test_seed.py` checks this in a fresh interpreter. Unit tests must never build a real `mssql+pyodbc` engine; otherwise the app and tests break for anyone without the driver.
- **Use `database.get_session()` through the module** (`import database`, then `database.get_session()`), not `from database import ...`: tests patch it with the rolled-back session (the `app_session` fixture), and `test_database.py` reloads the module, which replaces `DatabaseConfigError` with a new class.
- **Timestamps must be timezone-aware:** `models.UtcDateTime` rejects naive datetimes and stores UTC in `DATETIMEOFFSET`. Use `datetime.now(UTC)`, never `datetime.utcnow()`.
- **Use `Unicode()` for long text, not `UnicodeText`:** without a live connection SQLAlchemy compiles `UnicodeText` to the deprecated `NTEXT`; `Unicode()` with no length is `NVARCHAR(max)`.
- **A new NOT NULL column needs a server default:** hosted migrations run before the deploy, while the old code still inserts rows that don't name the column. On SQL Server, dropping a column with a default needs `mssql_drop_default=True` in the downgrade (see the `is_playground` migration).
- **Developer updates** (`docs/setup.md`, "Send a developer update"):
  - A comment counts only on an issue labelled `client-updates` (not a pull request), starting with `/update`, by an author whose `comment.author_association` is `OWNER`, `MEMBER` or `COLLABORATOR`. Check the comment's author, never the `sender`: the sender of an edit can be someone else.
  - `progress_notes.github_comment_id` has a **filtered** unique index (`WHERE github_comment_id IS NOT NULL`): SQL Server allows only one NULL in a UNIQUE constraint, and seeded notes have none. Use the same pattern for any other nullable unique column.
  - Notes belong to the project, not the repository: removing a repository leaves its notes.
  - Messages are plain text, shown with `white-space: pre-line`. Don't render their Markdown: that would need `innerHTML`.
- **The backfill** (`docs/setup.md`, step 7):
  - **Pushes aren't backfilled:** the REST API keeps no push history, and since October 2025 the Events API's pushes have no commit count (`ref`, `head`, `before` only).
  - **Pull request lists have `merged_at` but no `merged` flag,** which the webhook translator needs; `backfill` sets it from `merged_at`.
  - **The token goes only to `https://api.github.com/`:** `GitHubClient` checks every URL, including next-page links, and follows redirects only there, because urllib copies `Authorization` to a redirect. Never put the token in a message, `repr()` or log.
  - **Any GitHub Actions workflow on the default branch counts as CI,** bots included: the Playground's issue bot shows as "Automated checks passed" when its repository is backfilled. The webhook translator does the same.
  - **`flask` loads `.env` without overriding,** so under `dotenv -f .env.azure run`, `.env.azure`'s values win and `GITHUB_TOKEN` can stay in `.env`.
- **`next_steps` is no longer read or shown,** but the table and `NextStep` stay: dropping them in the same deploy would break the revision still running between the migration and the deploy. Drop them in a later migration, once no running code reads them.
- **Adding a value to a coded column** (`models.coded`) needs a hand-written migration that drops and re-creates its `CHECK` constraint: autogenerate doesn't detect it. `test_migrations.py` fails until that migration exists.
- **Database tests use the local dev database,** inside a transaction that's rolled back (the `session` fixture). They fail, rather than skip, when the schema is behind: run `alembic upgrade head`.
- **A CLI command that fails under `app_session` rolls back the test's own setup:** the command closes the shared session without committing, which rolls back to the savepoint the setup was written in. Call `app_session.commit()` after the setup (it only releases a savepoint; the test still rolls back), as `test_moderation.py` does.
- **Use `127.0.0.1` in `DATABASE_URL`, not `localhost`:** on Windows `localhost` resolves to IPv6 `::1` first, and the container is published on IPv4 only, so connections time out.
- **The SA password is set once:** SQL Server applies `MSSQL_SA_PASSWORD` only when its volume is created. After a change, the health check fails ("Password did not match"); reset with `docker compose down -v` (deletes data).
- **`docker compose up -d --wait` exits with 1** because the one-shot `create-database` service exits. Use `docker compose up -d`, then `docker compose ps -a`.
- **Never put `DATABASE_URL` in logs or error messages:** it contains the password.
- **Local webhooks** need a tunnel so GitHub can reach the local server; the tunnel URL changes between sessions on most free tunnels, so the webhook URL on the demo repos may need updating.
- **Production runs exactly one replica with one gunicorn worker:** Flask-SocketIO can't share connections across processes. Don't raise Container Apps' max replicas or gunicorn's `--workers` without adding a Socket.IO message queue.
- **No `.env` in the image:** production configuration comes from Container Apps secrets, read as environment variables. `.dockerignore` is an allow-list, and `test_container.py` checks it. A changed secret is read only after the revision restarts.
- **The hosted app's database login can't change the schema:**
  - Run migrations from your machine with the admin login in `.env.azure` (`dotenv -f .env.azure run -- alembic upgrade head`), before deploying the code that needs them.
  - Keep migrations compatible with the code already running: the old revision serves until the new one is ready.
  - Azure SQL's firewall admits only Azure services. Add your IP for the session, then remove it.
- **`.env.azure` holds the production secrets** (gitignored by `.env.*`). Inspect it by names and lengths only, never values.
- **The Playground** (`docs/playground.md`):
  - **It's the one page that names its repository.** `status_page.serialize_playground()` sends the repository's URLs only for a project with `is_playground`; a client's page must never get them. `render.js` uses the link only if it's an `https://github.com/` URL.
  - **Its 24-hour window applies when a page loads,** not to live updates.
  - **`remove-activity` doesn't reach open pages:** it runs in its own process, which can't emit to the server's Socket.IO connections. Pages drop the items when they reload or reconnect.
  - **Its bot must close issues with the reason `completed`,** or the close isn't shown. It must never expand issue text (`github.event.issue.title`, the body) in a `run:` step, only the number through `env:`.
  - **The app's domain is written outside this repository:** in the bot's comment, the issue template, the Playground's README and homepage, and its webhook. Update them if the domain changes.
  - **Its interaction limits expire 2027-06-06 20:31 UTC.** Renew them with the command in `docs/playground.md`.
- **`dotenv run` needs a command by name:** `dotenv -f .env.azure run -- .venv/Scripts/alembic.exe` fails with "Command not found". Activate the venv (or put `.venv/Scripts` on `PATH`) and call `alembic` or `flask`.
- **`az` on Windows is a `.cmd` file:** cmd.exe interprets `&` (in every database URL) and parentheses in its arguments, and values typed on a command line stay in shell history. Pass secrets as `"@file"` (quoted, for PowerShell) and delete the file.

## 12. Documentation

Additional documentation:
- `docs/architecture.md` - Architecture details. Planned.
- `docs/setup.md` - Environment setup (Docker SQL Server, ODBC driver; tunnel to come). Created.
- `docs/deploy.md` - Hosting on Azure: deploys, migrations, secrets, logs, costs. Created.
- `docs/playground.md` - The Playground: its repository, bot, webhook, moderation and renewals. Created.
- `docs/decisions/` - Architecture decision records. Created; `0001` is hosting.

Until then, `README.md` is the source of truth for scope, architecture and trade-offs.

Read relevant documentation before making changes to the corresponding systems.

## 13. Session Continuity

Current development context is maintained in:

`session_memory.md`

At the beginning of a new session:
- Read `session_memory.md` if it exists.
- Verify its information against the current codebase and Git state.
- Use it as historical context, not as unquestionable truth.

At the end of a substantial session:
- Update `session_memory.md` with progress, decisions, discoveries, and outstanding work.
- Keep permanent project rules in this file (`CLAUDE.md`), not in session memory.