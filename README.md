# Portfull

**A real-time project status dashboard for clients and developers.**
Portfull gives clients a clear view of how their projects are progressing without needing to understand GitHub. Developers connect their repositories, and Portfull turns commits, pull requests, and recent activity into a simple status page showing what's happening, what's been completed, and what's next.

The goal is to bridge the gap between how developers track their work and how clients want to see it.

Project structure can be found in: [repository.md](repository.md).

> **Status:** In development. MVP target: December 10, 2026, V1: December 31, 2026.
>
> **Demo:** [the Acme Bakery status page](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io), hosted on Azure. Its activity feed fills up once the demo repositories are connected.
>
> **Try it live:** open [the Playground's status page](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io/projects/playground), then [open an issue](https://github.com/its-bzak/portfull-playground/issues/new?template=say-hello.md) on [its repository](https://github.com/its-bzak/portfull-playground). The issue's title appears on the page about two seconds later, without a reload. A bot closes the issue shortly after, and that shows up too. You'll need a GitHub account.

---

## The problem

Developers work in GitHub, but it can sometimes feel technically deep for non-technical clients.

A client asking "How's the project going?" shouldn't need a GitHub account, know what a pull request is, or dig through commit history to find an answer.

Portfull turns development activity into a client-friendly progress dashboard, with live updates and a clear picture of what's happening behind the scenes.

## Features and release plan

Portfull is being built in two stages: an MVP built on the production architecture from day one, followed by V1 to support real users and multiple clients.

### MVP — December 10

The MVP focuses on one thing: turning real GitHub activity into a live, client-facing project status page, using the same event-driven architecture the finished product will run on.

- **GitHub webhooks.** Receive pushes, pull requests, issues, and CI status as they happen. Every delivery is signature-verified and processed idempotently.
- **History backfill.** When a repository is connected, load its recent pull requests, issues, CI results and developer updates once through the GitHub REST API, since webhooks only report new events.
- **Microsoft SQL Server.** Store repositories, events, and project progress in SQL Server, with SQLAlchemy models and Alembic migrations.
- **Live activity feed.** Use Socket.IO to push new activity to the browser the moment a webhook arrives, without a page refresh.
- **Client-facing status pages.** Give each project a simple page showing its current progress, last update, and what's coming next.
- **Plain-English progress.** Translate technical development activity into information clients can actually understand. The developer writes updates for the client as `/update` comments on a GitHub issue, and they appear on the client's page live.
- **Public demo.** Provide an immediately accessible example project backed by 2–3 real GitHub repositories, and a Playground where visitors open an issue and watch it appear live. No login required to explore the demo.

<badge color="success">MVP target: December 10</badge>

### V1 — December 31

V1 builds on the MVP's core and adds what's needed for real users and multiple clients.

- **Authentication.** GitHub OAuth for developers and magic-link authentication for clients.
- **Multi-client support.** Allow developers to manage multiple clients and their associated projects.
- **Self-serve repository connection.** Register webhooks automatically when a developer connects a repository.
- **Event reconciliation.** Periodically compare stored events against the GitHub API to recover any missed webhook deliveries.
- **Automated testing.** Expand test coverage across the backend and core functionality.
- **Continuous integration.** Introduce GitHub Actions workflows for automated testing and deployment.
- **AI-generated summaries (exploratory).** Potentially generate weekly client-friendly project summaries from repository activity.

<badge color="info">V1 target: December 31</badge>

---

## How it works

### MVP architecture

The MVP is event-driven from the start: GitHub pushes activity to Portfull, and Portfull pushes it to the browser.

```text
GitHub ──webhooks──► Flask Backend ◄──REST API (one-time backfill)── GitHub
                          │
                          │  verify signature, dedupe by delivery ID
                          V
                     SQL Server
                          │
                          ├── Repository events
                          ├── Project progress
                          └── Developer updates
                          │
                          V
                      Socket.IO
                          │
                          V
                  Client Dashboard
```

1. When a repository is connected (`flask connect-repo OWNER/NAME --backfill`), Portfull backfills its 50 newest events (pull requests, issues and CI results) and the developer's updates through the GitHub REST API. Each one is translated exactly as its webhook would have been, so a backfilled event and a later webhook for it are stored once. Pushes start from the connection: GitHub's REST API keeps no push history.
2. From then on, GitHub sends a webhook for each new event.
3. Flask verifies the webhook's signature, ignores duplicate deliveries, and stores the event in SQL Server.
4. A client's status page (`/projects/<slug>`) loads the project's current state from `GET /api/projects/<slug>`: its progress, the developer's 20 newest updates, the result of each repository's automated checks, and the 50 newest events, already written in plain English.
5. Each open status page joins its project's room over Socket.IO. Once a delivery is stored, its new event, any change to a repository's checks, and any change to the developer's updates are pushed to every page in that room, with no reload. A page that loses its connection reconnects and reloads the project, so it misses nothing.

   On the hosted demo, an event appears on an open page about 90 ms after its webhook is sent: the median of 30 test deliveries, of which about 34 ms is the server's work.

   With real GitHub issues on the Playground, an item appears about 1.6 s after the issue is created: the median of 10, with a 95th percentile of 2.1 s. Nearly all of that is GitHub's own delay before it sends the webhook.
6. The developer's updates for the client are comments on a GitHub issue labelled `client-updates` that start with `/update`. They arrive through the same signed webhooks and are stored apart from repository events. Only someone who can write to the repository can post one, and the page follows the comment: an edit changes the message, and a deletion removes it. Project progress (the milestones) is entered manually in the MVP.

### V1 architecture

V1 keeps the MVP's event pipeline and adds accounts, multiple clients, and a safety net for missed events.

```text
GitHub ──webhooks──► Flask Backend ◄──reconciliation job── GitHub REST API
                          │
                          V
                     SQL Server
                          │
                          V
                      Socket.IO
                          │
                          V
                  Client Dashboard

       Developer authentication ──> GitHub OAuth
       Client authentication ─────> Magic Links
```

---

## Tech stack

| Layer | MVP | V1 |
|---|---|---|
| Backend | Python, Flask | Python, Flask |
| Frontend | HTML, CSS, JavaScript | HTML, CSS, JavaScript |
| GitHub integration | Webhooks + REST API backfill | Webhooks + REST API backfill and reconciliation |
| Real-time | Flask-SocketIO | Flask-SocketIO |
| Database | Microsoft SQL Server | Microsoft SQL Server |
| ORM and migrations | SQLAlchemy, Alembic | SQLAlchemy, Alembic |
| Authentication | None for public demo | GitHub OAuth + Magic Links |
| Testing | pytest for webhook handling and models | Expanded pytest coverage |
| Hosting | Docker image on Azure Container Apps, Azure SQL Database | Azure Container Apps, Azure SQL Database |
| CI/CD | Manual deploys of commit-tagged images | GitHub Actions |

---

## Design decisions

A core goal of Portfull is to make deliberate engineering decisions: build the parts that define the product properly from day one, and defer the parts that don't.

| Decision | MVP approach | Why |
|---|---|---|
| GitHub integration | Webhooks + one-time REST backfill | Real-time updates are the core of the product; backfill fills in history webhooks can't provide |
| Database | SQL Server | It's the production database, so there's no migration later and the schema is designed for it from the start |
| Local database | SQL Server 2022 in Docker Compose | One command starts the same engine as production and creates the database; the port is bound to localhost only |
| ORM and migrations | SQLAlchemy + Alembic | Versioned, reviewable schema changes instead of hand-edited tables |
| Duplicate events | Delivery IDs in their own table, plus a per-repository key on each event | A redelivered webhook is ignored, and an event seen by both the backfill and a webhook is stored once |
| Timestamps | `DATETIMEOFFSET`, always UTC | GitHub sends some times with the author's local offset; converting on the way in keeps ordering and display unambiguous |
| Live updates | Socket.IO, one room per project. An update is sent only after the delivery is committed, and a page reloads the project when it reconnects | Webhook events reach open pages without polling. A page never shows an event that wasn't saved, and a dropped connection can't lose one |
| Live connections in production | One gunicorn worker with 100 threads; each open page holds one | Flask-SocketIO keeps connections in a single process. Threads, not gevent, because the SQL Server driver blocks in C code. About 95 pages can be open at once, plenty for the demo |
| Frontend serving | Flask serves the static files in `web/` | One origin for the page, the API and Socket.IO; no frontend build step |
| Running without a database | The page shows labelled sample data, only when the API says no database is configured | Anyone can run the page with no Docker or accounts; every other failure shows an error, so a client never sees made-up progress as theirs |
| Hosting | Azure Container Apps, one always-on replica, plus Azure SQL Database Basic | The same Docker image as locally, with the ODBC driver; HTTPS and WebSockets included; no cold start to miss a webhook; about $10 a month ([ADR 0001](docs/decisions/0001-host-on-azure-container-apps.md)) |
| Database access in production | The app's login can read and write rows only; migrations run separately with the admin login | A compromised app can't change or drop the schema |
| Authentication | Public demo without login | Interviewers and visitors can explore immediately |
| Updates for the client | `/update` comments on a GitHub issue labelled `client-updates`, stored apart from activity | The developer writes where they already work, the signed webhooks bring each message to the page live, and no login is needed: only comments by people who can write to the repository count |
| Summaries | Manual for now, AI later | The client view works without AI; generated summaries are an enhancement, not a dependency |
| Demo data | Real repositories behind Acme Bakery | Ensures the demo is populated with realistic activity |
| Live demo for visitors | The Playground: issues opened on a public repository appear on their own status page, and a bot closes each one about 20 seconds later. The page shows only the last 24 hours | A visitor triggers a real webhook and watches the whole pipeline, with nothing staged. The bot's close adds a second live event and keeps the issue list empty |

### Architectural trade-offs

**Why SQL Server from day one?**

SQL Server is the database Portfull will run on, so starting anywhere else means writing a migration I'd throw away. Building on it from the start means the schema, indexes, and queries are designed for SQL Server from the beginning. The cost is more setup: running SQL Server locally in Docker, installing the ODBC driver, and hosting a managed instance for the demo.

**Why webhooks from day one?**

A live dashboard is the product, and polling would only approximate it while burning through GitHub API rate limits. Webhooks bring their own concerns, and the MVP handles the essential ones:

- **Authenticity:** every delivery's `X-Hub-Signature-256` header is checked against the shared webhook secret before anything is stored.
- **Duplicates:** the `X-GitHub-Delivery` ID is the primary key of a `webhook_deliveries` table, so a redelivered event is ignored. It's a separate table because backfilled events have no delivery ID, and SQL Server allows only one NULL in a unique column.
- **History:** webhooks only report new events, so a repository is backfilled once through the REST API when it's connected. About 6 requests per repository; a token is optional for public repositories.
- **Local development:** a tunnel forwards GitHub's deliveries to the local Flask server.

Recovering events that were never delivered (for example, during downtime) is deferred to V1's reconciliation job.

**Why Azure Container Apps?**

The host had to run a Docker image, because the app needs Microsoft's ODBC driver. It had to keep one process always running, so that webhooks get a fast answer and Socket.IO has a single place to hold connections. And it had to stay cheap, since this is a portfolio project.

App Service was the first choice, but this Azure free trial has no App Service quota and can't request any. Container Apps runs the same image with one replica at 0.25 vCPU for about $5 a month, plus about $5 for Azure SQL Basic.

The trade-off is the database firewall. Container Apps' outbound addresses can change, so Azure SQL admits Azure services in general, not only this app. The data is protected by TLS, a long random password, and an app login that can't change the schema. A private endpoint would close that gap in V1. The full reasoning is in [ADR 0001](docs/decisions/0001-host-on-azure-container-apps.md), and operations are in [docs/deploy.md](docs/deploy.md).

**Why a Playground?**

Visitors can't push to my repositories, but anyone with a GitHub account can open an issue. The Playground turns that into a live demonstration: the issue's title arrives by webhook, and is verified, stored and pushed to every open page in about two seconds, most of which is GitHub's own delay.

The cost is moderation, because titles are public, untrusted text:
- The page writes them with `textContent`.
- It shows only the last 24 hours.
- GitHub's interaction limits keep out accounts less than a day old.
- Two commands, `list-activity` and `remove-activity`, find and remove an item.

It's also the one page that names its repository, which a client's page never does. Operations are in [docs/playground.md](docs/playground.md).

**Why no authentication in the MVP?**

The initial goal is to demonstrate the client experience, not build an account-management system. A public demo removes friction for interviewers and potential users. In the MVP, webhooks are registered manually on the demo repositories. Authentication arrives in V1 to support multiple clients and developers with a multi-tenant architecture.

**Why no AI summaries in the MVP?**

Plain-English progress is the point of the client view, but it doesn't depend on AI. Updates the developer writes prove the experience first; generated summaries can be added once there's real activity data to evaluate them against.

---

## Roadmap

### MVP — December 10

- [x] Write initial project specification and architecture decision record
- [x] Set up Flask application skeleton
- [x] Deploy a working hello-world application
- [x] Run SQL Server locally in Docker
- [x] Provision a hosted SQL Server instance
- [x] Create database models and the first Alembic migration
- [x] Build the webhook endpoint with signature verification and delivery deduplication
- [x] Backfill repository history through the GitHub REST API
- [x] Implement live activity feed with Socket.IO
- [x] Open a Playground where anyone can trigger a live event
- [x] Build client-facing project status page
- [x] Add plain-English progress and developer updates written on GitHub
- [x] Write pytest tests for webhook handling
- [ ] Configure demo using real repositories and register their webhooks
- [ ] Deploy publicly accessible demo
- [ ] Add README screenshot, demo link, and project motivation

### V1 — December 31

- [ ] Implement GitHub OAuth for developers
- [ ] Implement magic-link authentication for clients
- [ ] Register webhooks automatically when a repository is connected
- [ ] Add a reconciliation job for missed webhook deliveries
- [ ] Support multiple clients and projects
- [ ] Expand automated test coverage with pytest
- [ ] Set up GitHub Actions CI/CD
- [ ] Evaluate AI-generated weekly project summaries

---

## Running locally

The hosted demo is linked at the top of this page. Running Portfull yourself takes a couple of minutes and needs no database, Docker or accounts; the page then shows sample data for the Acme Bakery demo.

**Prerequisites:** Git and Python 3.11 or newer.

```bash
git clone https://github.com/its-bzak/portfull.git
cd portfull

python -m venv .venv
source .venv/bin/activate

pip install -r app/requirements.txt
```

The activation command depends on your shell:

| Shell | Command |
|---|---|
| macOS / Linux | `source .venv/bin/activate` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Windows Command Prompt | `.venv\Scripts\activate.bat` |
| Git Bash on Windows | `source .venv/Scripts/activate` |

If PowerShell says running scripts is disabled, allow local scripts for your account once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again.

Start the app and open http://127.0.0.1:5000, which takes you to the Acme Bakery demo at `/projects/acme-bakery`. Without a database, the page shows sample data, tagged "Sample data". With the local database from [docs/setup.md](docs/setup.md), it shows the project's real progress and the activity stored from its connected repositories. New activity then appears without a reload.

```bash
python app/app.py
```

`flask --app app/app.py run` works too, but its server has no WebSocket support, so live updates fall back to long-polling.

Run the tests from the repository root:

```bash
pytest
```

The status page doesn't need SQL Server, Docker or a webhook tunnel. To work on the database and webhook features, run SQL Server locally in Docker as described in [docs/setup.md](docs/setup.md), which also shows how to send signed test deliveries to the local server.

### Configuration

Portfull uses environment variables, which the app, the `flask` commands and the tests load from a `.env` file (copy [.env.example](.env.example) to start). Never commit secrets or access tokens. `DATABASE_URL`, `GITHUB_WEBHOOK_SECRET` and `GITHUB_TOKEN` are read so far; `SECRET_KEY` is for an upcoming feature.

| Variable | Purpose |
|---|---|
| `GITHUB_TOKEN` | Optional: a read-only token for the history backfill. Without one, GitHub allows 60 requests an hour, about 10 backfills ([docs/setup.md](docs/setup.md)) |
| `GITHUB_WEBHOOK_SECRET` | Verify that webhook deliveries come from GitHub |
| `DATABASE_URL` | SQLAlchemy URL for SQL Server (see [docs/setup.md](docs/setup.md)) |
| `MSSQL_SA_PASSWORD` | Password for the local SQL Server container's `sa` login (Docker Compose) |
| `SECRET_KEY` | Flask application secret |

In production, the same variables come from Azure Container Apps secrets, not a `.env` file, which never goes into the Docker image. See [docs/deploy.md](docs/deploy.md).

Additional configuration will be documented as authentication is introduced in V1.

---

## What I'd change with more time

Portfull intentionally starts with a limited scope. The MVP builds the core pipeline properly and defers account management and automation.

Some areas I'd like to explore as the project matures:

- Automating client-facing progress summaries instead of relying entirely on manual updates.
- Handling out-of-order webhook deliveries and recovering events missed during downtime.
- Introducing more sophisticated health monitoring for deployed applications.
- Adding notifications for significant project events.
- Expanding from a single public demo to a platform supporting multiple developers and clients.

---

## Why I built this

I wanted to build something that connects the technical side of software development with the experience of the people paying for it.

Developers already have tools like GitHub to track commits, pull requests, and builds. But that information isn't necessarily useful to a client who just wants to know whether their project is progressing.

Portfull is my attempt to bridge that gap while exploring practical backend engineering concepts: API integrations, database design, real-time communication, authentication, and event-driven architecture.

I'm building it incrementally, documenting the trade-offs along the way, and building the parts that define the product properly from the start.

## Feedback

Have an idea or found a bug? [Open an issue](https://github.com/its-bzak/portfull/issues).
