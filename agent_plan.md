# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Schema v1: SQLAlchemy models and the first Alembic migration
**Branch:** `feature/schema-v1`
**Status:** Implemented and verified; not yet pushed
**Last updated:** 2026-12-06

## Goal

`alembic upgrade head` creates every table the MVP needs in the local SQL Server, and `flask seed-demo` fills in the Acme Bakery demo project's written progress. The webhook endpoint, the backfill and the status page API can then be built on this schema without changing it.

## Schema

Two kinds of data, kept in separate tables (CLAUDE.md §3):

- **GitHub activity:** `repositories`, `activity_events`, `webhook_deliveries`.
- **Client communication, written by the developer:** `milestones`, `progress_notes`, `next_steps`.

| Table | Columns (besides `id`) | Notes |
|---|---|---|
| `projects` | `slug` (unique), `name`, `summary`, `status`, `created_at` | `status`: on_track / needs_attention / paused, set manually |
| `repositories` | `project_id`, `github_id` (unique), `full_name`, `display_name`, `checks_state`, `created_at` | `github_id` survives repository renames, unlike `full_name`. `checks_state`: passing / failing / pending, or NULL before CI reports |
| `activity_events` | `repository_id`, `kind`, `title`, `occurred_at`, `source_key`, `created_at` | `title` is already plain English. Unique on (`repository_id`, `source_key`) |
| `webhook_deliveries` | `delivery_id` (primary key), `event`, `received_at` | One row per `X-GitHub-Delivery` |
| `milestones` | `project_id`, `position`, `title`, `state` | `state`: done / in_progress / upcoming |
| `progress_notes` | `project_id`, `body`, `author`, `created_at` | The latest one is shown; older ones are kept |
| `next_steps` | `project_id`, `position`, `title` | Display-only to-dos: clients can't tick them |

`kind` takes the values `render.js` already knows: work_saved, review_started, feature_finished, item_added, item_resolved, checks_passed, checks_failed.

### Design decisions

- **Deliveries get their own table.** Backfilled events have no delivery ID, and SQL Server allows only one NULL in a UNIQUE column. A `webhook_deliveries` table keyed by the delivery ID (`UNIQUEIDENTIFIER`) deduplicates deliveries without a nullable unique column on events.
- **Events also have a natural key (`source_key`).** It identifies the GitHub object an event came from (for example a pull request and the action on it). It stops the same activity being stored twice when the backfill and a webhook overlap, or when the backfill is run again. The webhook feature decides the key format.
- **Titles are translated when they're written.** Events store the finished plain-English title, not raw payloads. This keeps reads simple. The trade-off: changing the wording later doesn't rewrite old events.
- **Timestamps are `DATETIMEOFFSET`, always in UTC.** A small column type rejects naive datetimes and converts aware ones to UTC before they're stored. GitHub sends some timestamps with local offsets (commit times in push events, for example). Values read back are timezone-aware UTC datetimes.
- **All text columns are `NVARCHAR`**, so non-ASCII text from GitHub survives. pyodbc also sends Python strings as `NVARCHAR` parameters, and comparing those against `VARCHAR` columns forces an implicit conversion that can stop SQL Server from using an index. The exception is the fixed status and kind codes: they're short `VARCHAR` columns with a `CHECK` constraint, because SQL Server has no enum type.
- **Every constraint has a predictable name,** through a SQLAlchemy naming convention. Otherwise SQL Server generates random names (`PK__projects__3213E83F…`), which make later migrations fragile.
- **Child rows are deleted with their parent** (`ON DELETE CASCADE`). Deleting a project removes its repositories, events, milestones, notes and next steps.
- **No stored "last updated" time on projects.** The API will work it out from the newest activity or note.

## Slices (one commit each)

1. **Plan:** this file.
2. **Models:** `app/models.py`, with unit tests that need no database: column types compiled for SQL Server, constraint names, UTC handling.
3. **Alembic and the first migration:**
   - Pin `alembic` in `app/requirements.txt`.
   - Add `alembic.ini` and `migrations/`. `env.py` reads `DATABASE_URL` through `app/database.py`, so there's one source of configuration.
   - Generate the first migration with autogenerate, then review it by hand.
   - Tests:
     - A unit test checks there's a single migration head and renders the migration's SQL offline, upgrade and downgrade.
     - Database tests check the database matches the models, and round-trip data in a transaction that's rolled back.
4. **Seed:** a `flask seed-demo` command that adds the Acme Bakery project, its milestones, latest note and next steps (the same content as `web/demo-data.js`). It doesn't add repositories or activity: those come from real GitHub repositories in the backfill feature.
5. **Docs:**
   - `docs/setup.md`: migrations and seeding.
   - README: roadmap and design decisions.
   - CLAUDE.md §4 and §5, `repository.md`, `session_memory.md`.

## Out of scope

The next features, each in its own PR:
- Webhook endpoint (signature verification, deduplication, translation).
- History backfill and connecting repositories.
- Status page API replacing `web/demo-data.js`.
- Socket.IO.
- Hosted SQL Server and deployment.

## Done when

- [x] `alembic upgrade head` creates all seven tables on the local container, and `alembic downgrade base` removes them.
- [x] A test proves the migration matches the models (no autogenerate differences).
- [x] `flask seed-demo` adds the demo project once; running it again changes nothing.
- [x] `pytest` passes on a machine without Docker (database tests skipped), and `pytest -m database` passes against the container.
- [x] Importing the app still loads neither `database.py` nor pyodbc, so the sample-data page runs without the ODBC driver.
- [x] The docs describe the new commands.

## Gotchas to handle

- **The status page must work without the database:** `app.py` must not import `database.py` or `models.py` at module level (CLAUDE.md §11). The seed command imports them inside the command function.
- **Migrations shouldn't import app code** that can change later. `env.py` renders the custom UTC column type as plain `sa.DateTime(timezone=True)` in generated migrations.
- **Alembic's `.ini` interpolation breaks on `%`** in URLs. `env.py` passes the engine or URL to Alembic directly, never through `config.set_main_option`.
- **Never print `DATABASE_URL`:** it contains the password.

## Found during implementation

- **`UnicodeText` compiles to `NTEXT`,** a deprecated type, whenever SQLAlchemy hasn't connected to check the server version. `progress_notes.body` uses `Unicode()` instead, which is always `NVARCHAR(max)`.
- **Alembic applies the models' naming convention at run time,** so an autogenerated `sa.Enum` in a migration gets its CHECK constraint name from the current `models.py`. The first migration writes those CHECK constraints out explicitly instead.
- **Autogenerate doesn't compare CHECK constraints.** `test_migrations.py` renders the migrations offline and checks that each CHECK constraint in the models appears in them.
- **Running Alembic inside pytest:** the standard `fileConfig` call in `env.py` would point logging at pytest's captured stderr. Tests pass `configure_logger=False`, which `env.py` checks.
- **Setting an environment variable to `""` in PowerShell deletes it,** so `.env` then fills it back in. To simulate "no database", set `DATABASE_URL` to a single space.
