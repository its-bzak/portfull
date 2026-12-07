# Portfull
 
**A real-time project status page that turns GitHub activity into plain English for non-technical clients.**
 
Developers connect their repositories. Portfull turns pull requests, issues, CI results and the developer's own updates into a simple, live status page, so a client can see how their project is going without a GitHub account.
 
**[Live demo](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io)** · **[Try it live (Playground)](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io/projects/playground)** · **[Run it locally](#running-locally)** · **[Design decisions](#design-decisions)**
 
<!-- Screenshot of the Acme Bakery status page goes here, added with the demo repositories (roadmap, MVP). -->
 
> **Status:** MVP in progress, target December 10, 2026. V1 target: December 31, 2026.
> The Acme Bakery demo's activity feed fills up once its demo repositories are connected.
 
## At a glance
 
- **Event-driven from day one:** GitHub webhooks → Flask → SQL Server → Socket.IO → the browser. No polling.
- **Fast:** on the hosted demo, an event appears on an open page about **90 ms** after its webhook is sent (median of 30 test deliveries; about 34 ms is server work).
- **Safe with untrusted input:** every webhook's signature is verified before anything is stored, duplicates are caught twice (by delivery ID and by a per-event key), and GitHub text is written to the page as text only.
- **Real production setup:** Docker image on Azure Container Apps with Azure SQL Database, about $10 a month, schema managed with Alembic migrations.
- **Tested:** pytest suite covering signatures, every supported event type, deduplication, the backfill, the API and live updates, run against a real SQL Server.
 
## Try it live
 
1. Open [the Playground's status page](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io/projects/playground).
2. [Open an issue](https://github.com/its-bzak/portfull-playground/issues/new?template=say-hello.md) on [its repository](https://github.com/its-bzak/portfull-playground) (you'll need a GitHub account).
3. Watch the issue's title appear about two seconds later, without a reload. A bot closes the issue shortly after, and that shows up too.
 
With 10 real issues, the median was 1.6 s from creating the issue to seeing it on the page (95th percentile 2.1 s). Nearly all of that is GitHub's own delay before it sends the webhook.
 
---
 
## The problem
 
A client asking "How's the project going?" shouldn't need a GitHub account, know what a pull request is, or dig through commit history to find out. Developers already track their work in GitHub, but that information isn't written for the people paying for it.
 
Portfull bridges that gap: it reads the activity developers already produce and presents it as a live, client-friendly progress page.
 
## How it works
 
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
 
1. **Connect:** `flask connect-repo OWNER/NAME --backfill` loads the repository's 50 newest events (pull requests, issues, CI results) and the developer's updates through the GitHub REST API. Each is translated exactly as its webhook would be, so an event seen by both is stored once. Pushes start from the connection, because GitHub's REST API keeps no push history.
2. **Receive:** GitHub sends a webhook for each new event. Flask verifies its signature, ignores duplicates, and stores it in SQL Server, already translated into plain English.
3. **Show:** a client's page (`/projects/<slug>`) loads the project from `GET /api/projects/<slug>`: its progress, the developer's 20 newest updates, each repository's checks, and the 50 newest events.
4. **Update live:** each open page joins its project's room over Socket.IO. Once a delivery is saved, the change is pushed to every page in that room. A page that loses its connection reconnects and reloads, so it misses nothing.
5. **Developer updates:** the developer writes `/update` comments on a GitHub issue labelled `client-updates`. They arrive through the same signed webhooks, and only people who can write to the repository can post one. Editing or deleting the comment changes the page too. Milestones are entered manually in the MVP.
 
## Tech stack
 
| Layer | Technology |
|---|---|
| Backend | Python, Flask, Flask-SocketIO |
| Frontend | HTML, CSS, JavaScript (no framework, no build step) |
| GitHub integration | Webhooks + REST API backfill |
| Database | Microsoft SQL Server (Docker locally, Azure SQL Database hosted) |
| ORM and migrations | SQLAlchemy, Alembic |
| Testing | pytest |
| Hosting | Docker image on Azure Container Apps |
| CI/CD | Manual deploys of commit-tagged images (GitHub Actions planned for V1) |
 
---
 
## Design decisions
 
The rule throughout: build the parts that define the product properly from day one, and defer the parts that don't.
 
| Decision | Choice | Why |
|---|---|---|
| GitHub integration | Webhooks + one-time REST backfill | Real-time updates are the product; the backfill supplies history webhooks can't |
| Database | SQL Server from day one | It's the production database, so there's no throwaway migration later |
| Duplicate events | Delivery IDs in their own table, plus a per-repository key on each event | A redelivered webhook is ignored, and an event seen by the backfill and a webhook is stored once |
| Timestamps | `DATETIMEOFFSET`, always UTC | GitHub sends some times with local offsets; converting on the way in keeps ordering unambiguous |
| Live updates | Socket.IO, one room per project, sent only after the database commit | A page never shows an event that wasn't saved, and a dropped connection can't lose one |
| Concurrency | One gunicorn worker with 100 threads | Flask-SocketIO keeps connections in one process; threads, not gevent, because the SQL Server driver blocks in C code |
| Database access | The app's login reads and writes rows only; migrations use a separate admin login | A compromised app can't change or drop the schema |
| Hosting | Azure Container Apps, one always-on replica, plus Azure SQL Basic | Same Docker image as locally, WebSockets included, no cold start to miss a webhook ([ADR 0001](docs/decisions/0001-host-on-azure-container-apps.md)) |
| Client updates | `/update` comments on a labelled GitHub issue | The developer writes where they already work, and no login is needed |
| Authentication | None in the MVP | Interviewers and visitors can explore the demo immediately |
| Summaries | Written by the developer now, AI later | The client view works without AI; generated summaries are an enhancement |
| Running without a database | Labelled sample data, only when the API says no database is configured | Anyone can run the page with no setup, and every other failure shows an error, so a client never sees made-up progress |
 
<details>
<summary><b>Why SQL Server from day one?</b></summary>
 
SQL Server is the database Portfull will run on, so starting anywhere else means writing a migration I'd throw away. Building on it from the start means the schema, indexes and queries are designed for it from the beginning. The cost is more setup: running SQL Server locally in Docker, installing the ODBC driver, and hosting a managed instance for the demo.
</details>
 
<details>
<summary><b>Why webhooks from day one?</b></summary>
 
A live dashboard is the product, and polling would only approximate it while burning through GitHub API rate limits. Webhooks bring their own concerns, and the MVP handles the essential ones:
 
- **Authenticity:** every delivery's `X-Hub-Signature-256` header is checked against the shared webhook secret before anything is stored.
- **Duplicates:** the `X-GitHub-Delivery` ID is the primary key of a `webhook_deliveries` table, so a redelivered event is ignored. It's a separate table because backfilled events have no delivery ID, and SQL Server allows only one NULL in a unique column.
- **History:** webhooks only report new events, so a repository is backfilled once through the REST API when it's connected. About 6 requests per repository; a token is optional for public repositories.
- **Local development:** a tunnel forwards GitHub's deliveries to the local Flask server.
 
Recovering events that were never delivered (for example, during downtime) is deferred to V1's reconciliation job.
</details>
 
<details>
<summary><b>Why Azure Container Apps?</b></summary>
 
The host had to run a Docker image, because the app needs Microsoft's ODBC driver. It had to keep one process always running, so that webhooks get a fast answer and Socket.IO has a single place to hold connections. And it had to stay cheap, since this is a portfolio project.
 
App Service was the first choice, but this Azure free trial has no App Service quota and can't request any. Container Apps runs the same image with one replica at 0.25 vCPU for about $5 a month, plus about $5 for Azure SQL Basic.
 
The trade-off is the database firewall. Container Apps' outbound addresses can change, so Azure SQL admits Azure services in general, not only this app. The data is protected by TLS, a long random password, and an app login that can't change the schema. A private endpoint would close that gap in V1. The full reasoning is in [ADR 0001](docs/decisions/0001-host-on-azure-container-apps.md), and operations are in [docs/deploy.md](docs/deploy.md).
</details>
 
<details>
<summary><b>Why a Playground?</b></summary>
 
Visitors can't push to my repositories, but anyone with a GitHub account can open an issue. The Playground turns that into a live demonstration: the issue's title arrives by webhook, and is verified, stored and pushed to every open page in about two seconds, most of which is GitHub's own delay.
 
The cost is moderation, because titles are public, untrusted text:
- The page writes them with `textContent`.
- It shows only the last 24 hours.
- GitHub's interaction limits keep out accounts less than a day old.
- Two commands, `list-activity` and `remove-activity`, find and remove an item.
 
It's also the one page that names its repository, which a client's page never does. Operations are in [docs/playground.md](docs/playground.md).
</details>
 
<details>
<summary><b>Why no authentication or AI summaries in the MVP?</b></summary>
 
The initial goal is to demonstrate the client experience, not build an account-management system. A public demo removes friction for interviewers and potential users. In the MVP, webhooks are registered manually on the demo repositories. Authentication arrives in V1 to support multiple clients and developers with a multi-tenant architecture.
 
Plain-English progress is the point of the client view, but it doesn't depend on AI. Updates the developer writes prove the experience first; generated summaries can be added once there's real activity data to evaluate them against.
</details>
 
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
 
V1 keeps the MVP's event pipeline and adds accounts, multiple clients, and a safety net for missed events.
 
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
 
Running Portfull yourself takes a couple of minutes and needs no database, Docker or accounts; the page then shows labelled sample data for the Acme Bakery demo.
 
**Prerequisites:** Git and Python 3.11 or newer.
 
```bash
git clone https://github.com/its-bzak/portfull.git
cd portfull
 
python -m venv .venv
source .venv/bin/activate      # see the table below for Windows
 
pip install -r app/requirements.txt
python app/app.py               # then open http://127.0.0.1:5000
```
 
<details>
<summary>Activating the virtual environment on other shells</summary>
 
| Shell | Command |
|---|---|
| macOS / Linux | `source .venv/bin/activate` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Windows Command Prompt | `.venv\Scripts\activate.bat` |
| Git Bash on Windows | `source .venv/Scripts/activate` |
 
If PowerShell says running scripts is disabled, allow local scripts for your account once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again.
</details>
 
The app opens the Acme Bakery demo at `/projects/acme-bakery`. With the local database from [docs/setup.md](docs/setup.md), it shows real progress and activity from connected repositories, and new activity appears without a reload. `flask --app app/app.py run` also works, but its server has no WebSocket support, so live updates fall back to long-polling.
 
Run the tests from the repository root with `pytest`. To work on the database and webhook features, run SQL Server locally in Docker as described in [docs/setup.md](docs/setup.md), which also shows how to send signed test deliveries to the local server.
 
### Configuration
 
Environment variables are loaded from a `.env` file by the app, the `flask` commands and the tests (copy [.env.example](.env.example) to start). Never commit secrets or access tokens. `DATABASE_URL`, `GITHUB_WEBHOOK_SECRET` and `GITHUB_TOKEN` are read so far; `SECRET_KEY` is for an upcoming feature.
 
| Variable | Purpose |
|---|---|
| `GITHUB_TOKEN` | Optional: a read-only token for the history backfill. Without one, GitHub allows 60 requests an hour, about 10 backfills ([docs/setup.md](docs/setup.md)) |
| `GITHUB_WEBHOOK_SECRET` | Verify that webhook deliveries come from GitHub |
| `DATABASE_URL` | SQLAlchemy URL for SQL Server (see [docs/setup.md](docs/setup.md)) |
| `MSSQL_SA_PASSWORD` | Password for the local SQL Server container's `sa` login (Docker Compose) |
| `SECRET_KEY` | Flask application secret |
 
In production, the same variables come from Azure Container Apps secrets, not a `.env` file, which never goes into the Docker image. See [docs/deploy.md](docs/deploy.md).
 
## Documentation
 
- [docs/setup.md](docs/setup.md): local SQL Server, webhooks, developer updates and the backfill
- [docs/deploy.md](docs/deploy.md): deploying to Azure, migrations, secrets, logs and costs
- [docs/playground.md](docs/playground.md): the Playground's repository, bot, webhook and moderation
- [docs/decisions/](docs/decisions/): architecture decision records
- [repository.md](repository.md): repository layout
 
---
 
## What I'd change with more time
 
- Automating client-facing progress summaries instead of relying entirely on manual updates.
- Handling out-of-order webhook deliveries and recovering events missed during downtime.
- Introducing more sophisticated health monitoring for deployed applications.
- Adding notifications for significant project events.
- Expanding from a single public demo to a platform supporting multiple developers and clients.
 
## Why I built this
 
I wanted to build something that connects the technical side of software development with the experience of the people paying for it. Portfull is my attempt to bridge that gap while exploring practical backend engineering: API integrations, database design, real-time communication, and event-driven architecture.
 
I'm building it incrementally, documenting the trade-offs along the way, and building the parts that define the product properly from the start.
 
## Feedback
 
Have an idea or found a bug? [Open an issue](https://github.com/its-bzak/portfull/issues).
 
