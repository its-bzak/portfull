# Repository Layout

This is the layout of the repository for the Portfull project. This can be referenced to understand the structure of the project and where to find specific files and directories.

```
portfull                            (repository root)
├── app                             (flask backend)
│   ├── tests                       (pytest tests)
│   ├── requirements.txt
│   └── app.py                      (serves web/ at the site root)
│
├── web                             (HTML5 frontend, static files)
│   ├── index.html                  (client status page)
│   ├── index.js                    (entry module)
│   ├── render.js                   (DOM rendering)
│   ├── icons.js                    (vendored Octicons, MIT)
│   ├── demo-data.js                (sample Acme Bakery data)
│   ├── styles.css
│   └── favicon.svg
│
├── .venv                           (python virtual environment, not committed)
├── .env.example
├── .gitignore
├── pytest.ini
├── CLAUDE.md                       (project rules for Claude Code)
├── session_memory.md               (development context between sessions)
├── repository.md
└── README.md
```

Planned: `docs/` (architecture, setup, decision records) and Alembic `migrations/`.
