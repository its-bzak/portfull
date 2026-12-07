# Repository Layout

This is the layout of the repository for the Portfull project. This can be referenced to understand the structure of the project and where to find specific files and directories.

```
portfull                            (repository root)
├── app                             (flask backend)
│   ├── tests                       (pytest tests; conftest.py loads .env)
│   │   └── payloads                (trimmed GitHub webhook payloads for tests)
│   ├── requirements.txt
│   ├── database.py                 (SQL Server connection and sessions)
│   ├── models.py                   (database tables, as SQLAlchemy models)
│   ├── github_events.py            (webhook signatures, plain-English translation)
│   ├── deliveries.py               (stores deliveries and their activity)
│   ├── webhooks.py                 (POST /webhooks/github)
│   ├── status_page.py              (a project's status page data, and its live updates)
│   ├── live.py                     (Socket.IO: a room per project, publishing stored deliveries)
│   ├── api.py                      (GET /api/projects/<slug>)
│   ├── repositories.py             (connecting a GitHub repository to a project)
│   ├── github_api.py               (reading GitHub's REST API, over urllib)
│   ├── backfill.py                 (loading a repository's recent history, translated as webhooks are)
│   ├── moderation.py               (listing and removing activity, for the Playground)
│   ├── seed.py                     (the Acme Bakery demo project and the Playground)
│   └── app.py                      (serves web/ and /projects/<slug>; CLI commands; `python app/app.py`)
│
├── migrations                      (Alembic schema migrations)
│   ├── versions                    (one file per migration)
│   └── env.py
│
├── docs
│   ├── setup.md                    (local SQL Server in Docker)
│   ├── deploy.md                   (hosting on Azure: deploys, migrations, secrets, costs)
│   ├── playground.md               (the Playground: its repository, bot, webhook, moderation)
│   └── decisions                   (architecture decision records)
│       └── 0001-host-on-azure-container-apps.md
│
├── web                             (HTML5 frontend, static files)
│   ├── index.html                  (client status page)
│   ├── index.js                    (entry module)
│   ├── api.js                      (loads a project from the API)
│   ├── live.js                     (live updates over Socket.IO, no DOM)
│   ├── render.js                   (DOM rendering)
│   ├── icons.js                    (vendored Octicons, MIT)
│   ├── demo-data.js                (sample data, shown without a database)
│   ├── styles.css
│   ├── favicon.svg
│   └── vendor                      (vendored socket.io-client, MIT; README.md says where from)
│
├── .venv                           (python virtual environment, not committed)
├── .env.example
├── .gitignore
├── .dockerignore                   (what the Docker image may contain)
├── alembic.ini                     (Alembic config)
├── compose.yaml                    (local SQL Server for development)
├── Dockerfile                      (production image, run on Azure Container Apps)
├── pytest.ini
├── CLAUDE.md                       (project rules for Claude Code)
├── agent_plan.md                   (scope of the feature in progress)
├── session_memory.md               (development context between sessions)
├── repository.md
└── README.md
```

Planned: `docs/architecture.md`.

The Playground's issue template and bot live in their own repository, [`its-bzak/portfull-playground`](https://github.com/its-bzak/portfull-playground), cloned beside this one as `../portfull-playground`.
