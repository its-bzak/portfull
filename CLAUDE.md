# CLAUDE.md

## 1. Project Overview

**Project:** Portfull

**Purpose:** A real-time project status dashboard that turns GitHub activity (commits, pull requests, issues, CI status) into a plain-English, client-facing status page. It lets non-technical clients see how their project is progressing without a GitHub account or knowing what a pull request is.

**Target users:**
- Freelance developers and small agencies who want to keep clients informed.
- Their non-technical clients, who view a read-only status page.
- Recruiters and interviewers exploring the public demo (no login).

**Current status:** MVP (in development). The schema, the webhook endpoint and the status page API are built, and the page shows real data from SQL Server; the backfill, Socket.IO and deployment (decided: Azure App Service + Azure SQL Database) are not yet.

**Primary goals:**
- Turn real GitHub activity into a live, client-facing status page.
- Build the core pipeline on the production architecture from day one: GitHub webhooks → Flask → SQL Server → Socket.IO → browser.
- Document engineering decisions and trade-offs clearly (README, ADRs), since this is also a portfolio project.

## 2. Technology Stack

- **Language:** Python 3 (backend), JavaScript (frontend)
- **Frontend:** Plain HTML, CSS and JavaScript in `web/`, with the Socket.IO client for live updates. No frontend framework.
- **Backend:** Flask, Flask-SocketIO
- **Database:** Microsoft SQL Server (local instance in Docker; hosted instance for the demo)
- **ORM:** SQLAlchemy, with Alembic for migrations (SQL Server driver: pyodbc + Microsoft ODBC Driver for SQL Server)
- **Package manager:** pip with a virtual environment (`.venv`)
- **Testing:** pytest
- **Infrastructure:** Docker for local SQL Server; a tunnel to forward GitHub webhooks to a local server; GitHub Actions CI planned for V1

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
- **Manual progress notes in the MVP** — AI-generated summaries are a V1 exploration, not a dependency.

## 4. Project Structure

```text
portfull/
├── app/                  # Flask backend
│   ├── app.py            # Flask entry point; web/ at the site root, /projects/<slug> (/ redirects to the demo); `seed-demo`, `connect-repo`
│   ├── database.py       # SQLAlchemy engine from DATABASE_URL (lazy), get_session(), check_connection()
│   ├── models.py         # SQLAlchemy models (schema), UtcDateTime, naming convention
│   ├── github_events.py  # Webhook signatures and event → plain-English translation (no Flask, no database)
│   ├── deliveries.py     # record_delivery(): delivery dedup, activity storage, checks_state
│   ├── webhooks.py       # Blueprint: POST /webhooks/github
│   ├── status_page.py    # load_status_page(): a project's page data, shaped like web/demo-data.js
│   ├── api.py            # Blueprint: GET /api/projects/<slug> (404, 500, 503 with code database_not_configured)
│   ├── repositories.py   # connect_repository() for `flask connect-repo`
│   ├── seed.py           # Acme Bakery demo project (written progress only)
│   ├── requirements.txt  # Python dependencies (runtime and test)
│   └── tests/            # pytest tests; conftest.py loads .env, database fixtures
│       └── payloads/     # Trimmed GitHub webhook payloads (placeholder repo octo-org/website)
├── docs/
│   └── setup.md          # Local SQL Server in Docker, ODBC driver, troubleshooting
├── web/                  # Frontend: static files served by Flask
│   ├── index.html        # Client status page markup
│   ├── index.js          # Entry module: reads the slug, picks real data, sample data or an error state
│   ├── api.js            # fetchProject(): GET /api/projects/<slug>, as project / no-database / not-found / error
│   ├── render.js         # DOM rendering only (no data loading, no sockets)
│   ├── icons.js          # A few Octicons as inline SVG path data (MIT, vendored)
│   ├── demo-data.js      # Sample Acme Bakery data, shaped like the API; shown only without a database
│   ├── styles.css        # Design tokens (GitHub Primer light) and component styles
│   └── favicon.svg
├── migrations/           # Alembic: env.py (reads DATABASE_URL via database.py), versions/
├── alembic.ini           # Alembic config; no database URL in it
├── compose.yaml          # Local SQL Server 2022 + one-shot create-database step
├── pytest.ini            # Test paths; puts app/ on sys.path; `database` marker
├── .env.example          # Required environment variables (no real values)
├── repository.md         # Repository layout notes
├── README.md             # Product overview, roadmap, design decisions
├── CLAUDE.md             # This file: permanent project rules
├── agent_plan.md         # Goal, scope and definition of done for the feature in progress
└── session_memory.md     # Current development context between sessions
```

Planned, not yet created: `docs/architecture.md`, `docs/decisions/` (ADRs).

Important files:
- `app/app.py` - Flask application entry point
- `README.md` - Source of truth for MVP/V1 scope, roadmap and trade-offs
- `.env.example` - Every environment variable the app needs: `GITHUB_TOKEN`, `GITHUB_WEBHOOK_SECRET`, `DATABASE_URL`, `MSSQL_SA_PASSWORD`, `SECRET_KEY`

## 5. Development Commands

```bash
# Install dependencies
python -m venv .venv
source .venv/bin/activate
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

# Start development server
flask --app app/app.py run --debug
# (Once Flask-SocketIO is added, start the app with socketio.run(app) instead,
#  so WebSocket connections work.)

# Build
# Not applicable (no build step; the frontend is static files)

# Run tests
pytest            # from the repo root; config in pytest.ini
pytest -m database   # only the tests that need SQL Server (skipped without DATABASE_URL)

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

Webhook handling must be tested for at least: a valid delivery, a missing or invalid signature, a duplicate delivery ID, and each supported event type.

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
- **Sample data only for the API's own "no database" answer:** the page shows `demo-data.js` only for a 503 with `code: "database_not_configured"`. Hosts such as Azure App Service answer 503 themselves while the app is down, and every other failure must show the error state: a client must never see sample data as their project. Static paths in `index.html` stay absolute (`/index.js`), because the page is served at `/projects/<slug>`.
- **Webhook signatures** must be computed over the raw body (`request.get_data()`), not re-serialized JSON, or verification fails.
- **GitHub expects a fast webhook response** (within about 10 seconds) and does not automatically redeliver failed deliveries. Respond quickly, and rely on the V1 reconciliation job to recover missed events.
- **Flask-SocketIO** needs the app started through `socketio.run(app)` (or a compatible server) for WebSockets to work; plain `flask run` may fall back to long-polling.
- **SQL Server driver:** pyodbc needs the Microsoft ODBC Driver for SQL Server installed on the machine; use `NVARCHAR` for text from GitHub (names, commit messages) so non-ASCII characters survive.
- **pyodbc only loads with an ODBC driver manager:** on macOS and Linux it needs unixODBC. So importing the app must not load pyodbc, and the app must start and serve the status page without `DATABASE_URL`. Importing `database`, `models` and SQLAlchemy at module level is fine: only `database.get_engine()` loads pyodbc, on its first call. `test_seed.py` checks this in a fresh interpreter. Unit tests must never build a real `mssql+pyodbc` engine; otherwise the app and tests break for anyone without the driver.
- **Use `database.get_session()` through the module** (`import database`, then `database.get_session()`), not `from database import ...`: tests patch it with the rolled-back session (the `app_session` fixture), and `test_database.py` reloads the module, which replaces `DatabaseConfigError` with a new class.
- **Timestamps must be timezone-aware:** `models.UtcDateTime` rejects naive datetimes and stores UTC in `DATETIMEOFFSET`. Use `datetime.now(UTC)`, never `datetime.utcnow()`.
- **Use `Unicode()` for long text, not `UnicodeText`:** without a live connection SQLAlchemy compiles `UnicodeText` to the deprecated `NTEXT`; `Unicode()` with no length is `NVARCHAR(max)`.
- **Adding a value to a coded column** (`models.coded`) needs a hand-written migration that drops and re-creates its `CHECK` constraint: autogenerate doesn't detect it. `test_migrations.py` fails until that migration exists.
- **Database tests use the local dev database,** inside a transaction that's rolled back (the `session` fixture). They fail, rather than skip, when the schema is behind: run `alembic upgrade head`.
- **Use `127.0.0.1` in `DATABASE_URL`, not `localhost`:** on Windows `localhost` resolves to IPv6 `::1` first, and the container is published on IPv4 only, so connections time out.
- **The SA password is set once:** SQL Server applies `MSSQL_SA_PASSWORD` only when its volume is created. After a change, the health check fails ("Password did not match"); reset with `docker compose down -v` (deletes data).
- **`docker compose up -d --wait` exits with 1** because the one-shot `create-database` service exits. Use `docker compose up -d`, then `docker compose ps -a`.
- **Never put `DATABASE_URL` in logs or error messages:** it contains the password.
- **Local webhooks** need a tunnel so GitHub can reach the local server; the tunnel URL changes between sessions on most free tunnels, so the webhook URL on the demo repos may need updating.

## 12. Documentation

Additional documentation (planned; create these as the MVP is built):
- `docs/architecture.md` - Architecture details
- `docs/setup.md` - Environment setup (Docker SQL Server, ODBC driver; tunnel to come). Created.
- `docs/decisions/` - Architecture decision records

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