# Portfull

**A real-time project status dashboard for clients and developers.**
Portfull gives clients a clear view of how their projects are progressing without needing to understand GitHub. Developers connect their repositories, and Portfull turns commits, pull requests, and recent activity into a simple status page showing what's happening, what's been completed, and what's next.

The goal is to bridge the gap between how developers track their work and how clients want to see it.

Project structure can be found in: [repository.md](repository.md).

> **Status:** In development. MVP target: December 5, 2026, V1: December 31, 2026.

---

## The problem

Developers work in GitHub, but it can sometimes feel technically deep for non-technical clients.

A client asking "How's the project going?" shouldn't need a GitHub account, know what a pull request is, or dig through commit history to find an answer.

Portfull turns development activity into a client-friendly progress dashboard, with live updates and a clear picture of what's happening behind the scenes.

## Features and release plan

Portfull is being built in two stages: a lean MVP to prove the core experience, followed by V1 to make it a fully functional platform.

### MVP — December 5

The MVP focuses on one thing: turning real GitHub activity into a live, client-facing project status page.

- **GitHub integration.** Pull commits, pull requests, and recent activity from selected repositories using the GitHub API.
- **Database caching.** Store retrieved repository data to reduce unnecessary API calls and avoid hitting GitHub rate limits.
- **Client-facing status pages.** Give each project a simple page showing its current progress, last update, and what's coming next.
- **Plain-English progress.** Translate technical development activity into information clients can actually understand. Manually entered progress notes and next steps are supported initially.
- **Live activity feed.** Use Socket.IO to push new activity to the browser without requiring a page refresh.
- **Public demo.** Provide an immediately accessible example project backed by 2–3 real GitHub repositories. No login required to explore the demo.

<badge color="success">MVP target: December 5</badge>

### V1 — December 31

V1 builds on the MVP's core experience and introduces the infrastructure needed for real users and multiple clients.

- **Authentication.** GitHub OAuth for developers and magic-link authentication for clients.
- **GitHub webhooks.** Replace periodic API polling with event-driven updates when repository activity changes.
- **Microsoft SQL Server.** Move from the MVP database to SQL Server.
- **Multi-client support.** Allow developers to manage multiple clients and their associated projects.
- **Automated testing.** Expand test coverage across the backend and core functionality.
- **Continuous integration.** Introduce GitHub Actions workflows for automated testing and deployment.
- **AI-generated summaries (exploratory).** Potentially generate weekly client-friendly project summaries from repository activity.

<badge color="info">V1 target: December 31</badge>

---

## How it works

### MVP architecture

The MVP deliberately uses a simpler architecture to prioritize shipping a working product.

```text
GitHub API
    │
    V
Flask Backend
    │
    V
Database (SQLAlchemy)
    │
    ├── Cached repository activity
    ├── Project progress
    └── Next steps
    │
    V
Socket.IO
    │
    V
Client Dashboard
```

1. Portfull retrieves commits, pull requests, and recent activity from selected GitHub repositories.
2. Retrieved data is cached in the database to reduce API requests.
3. Project progress and next steps are maintained separately, with next steps entered manually.
4. The dashboard reads project information from the database.
5. Socket.IO pushes new activity to connected browsers without requiring a refresh.

### V1 architecture

V1 evolves the MVP into a more event-driven, multi-user platform.

```text
GitHub ──webhooks──► Flask Backend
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

Webhooks replace repeated polling, while authentication and multi-client support make the platform usable beyond its original demo.

---

## Tech stack

| Layer | MVP | V1 |
|---|---|---|
| Backend | Python, Flask | Python, Flask |
| Frontend | HTML, CSS, JavaScript | HTML, CSS, JavaScript |
| GitHub integration | GitHub REST API | GitHub API + Webhooks |
| Real-time | Flask-SocketIO | Flask-SocketIO |
| Database | SQLite | Microsoft SQL Server |
| ORM | SQLAlchemy | SQLAlchemy |
| Authentication | None for public demo | GitHub OAuth + Magic Links |
| Testing | Initial tests | Expanded pytest coverage |
| CI/CD | Deployment setup | GitHub Actions |

---

## Design decisions

A core goal of Portfull is to make deliberate engineering decisions rather than introduce complexity early on.

| Decision | MVP approach | Why |
|---|---|---|
| Authentication | Public demo without login | Interviewers and visitors should be able to explore immediately |
| GitHub integration | API polling | Simpler to implement and sufficient for the initial scope |
| Database | SQLite | Easier and cheaper to deploy than SQL Server for the MVP |
| ORM | SQLAlchemy | Keeps database-specific logic separate and makes a future database migration easier |
| Real-time updates | Socket.IO | Demonstrates event-driven communication without requiring full webhook infrastructure |
| Project progress | Manually maintained notes | Separates client-facing communication from raw technical activity |
| Demo data | Real repositories behind Acme Bakery | Ensures the demo is populated with realistic activity |

### Architectural trade-offs

**Why not SQL Server from day one?**

SQL Server introduces hosting and configuration complexity. To hit the MVP deadline, I've decided using SQLite with SQLAlchemy allows development to focus on the application itself, while still keeping the option open to migrate to SQL Server in V1.

**Why no authentication in the MVP?**

The initial goal is to demonstrate the client experience, not build an account-management system. A public demo removes friction for interviewers and potential users. Authentication will be added in V1 to support multiple clients and developers, with a multi-tenant architecture.

**Why polling before webhooks?**

Polling is straightforward to implement and sufficient for a small number of repositories. Webhooks introduce additional concerns around signature verification, duplicate deliveries, missed events, and retry handling.

Those concerns are worth addressing when building V1, rather than delaying the initial MVP release.

---

## Roadmap

### MVP — December 5

- [x] Write initial project specification and architecture decision record
- [x] Set up Flask application skeleton
- [ ] Deploy a working hello-world application
- [ ] Integrate GitHub API
- [ ] Create database models
- [ ] Implement repository activity caching
- [ ] Build client-facing project status page
- [ ] Add plain-English progress and manually maintained next steps
- [ ] Implement live activity feed with Socket.IO
- [ ] Configure demo using real repositories
- [ ] Deploy publicly accessible demo
- [ ] Add README screenshot, demo link, and project motivation

### V1 — December 31

- [ ] Implement GitHub OAuth for developers
- [ ] Implement magic-link authentication for clients
- [ ] Replace polling with GitHub webhooks
- [ ] Migrate database to Microsoft SQL Server
- [ ] Support multiple clients and projects
- [ ] Expand automated test coverage with pytest
- [ ] Set up GitHub Actions CI/CD
- [ ] Evaluate AI-generated weekly project summaries

---

## Running locally

> Setup instructions will be finalized as the MVP infrastructure is completed.

```bash
git clone https://github.com/its-bzak/portfull.git
cd portfull

python -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

### Configuration

Portfull uses environment variables for configuration. Never commit secrets or access tokens.

| Variable | Purpose |
|---|---|
| `GITHUB_TOKEN` | Access GitHub repositories and retrieve activity |
| `DATABASE_URL` | Database connection string |
| `SECRET_KEY` | Flask application secret |

Additional configuration will be documented as authentication and webhook support are introduced in V1.

---

## What I'd change with more time

Portfull intentionally starts with a limited scope. The MVP prioritizes a working, accessible client experience over production-level account management and infrastructure.

Some areas I'd like to explore as the project matures:

- Automating client-facing progress summaries instead of relying entirely on manual updates.
- Handling missed, duplicate, and out-of-order GitHub webhook deliveries.
- Introducing more sophisticated health monitoring for deployed applications.
- Adding notifications for significant project events.
- Expanding from a single public demo to a platform supporting multiple developers and clients.

---

## Why I built this

I wanted to build something that connects the technical side of software development with the experience of the people paying for it.

Developers already have tools like GitHub to track commits, pull requests, and builds. But that information isn't necessarily useful to a client who just wants to know whether their project is progressing.

Portfull is my attempt to bridge that gap while exploring practical backend engineering concepts: API integrations, database design, caching, real-time communication, authentication, and event-driven architecture.

I'm building it incrementally, documenting the trade-offs along the way, and prioritizing a working product over an overly ambitious first release.

## Feedback

Have an idea or found a bug? [Open an issue](https://github.com/its-bzak/portfull/issues).