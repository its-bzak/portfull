# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Run SQL Server locally and connect the app to it
**Branch:** `feature/database-models`
**Status:** Implemented and verified; in review (pull request into `main`)
**Last updated:** 2026-12-05

## Goal

`docker compose up -d` runs Microsoft SQL Server 2022 locally, with the `portfull` database created automatically, and the Flask app has a tested way to connect to it.

This feature creates **no tables**. It is the smallest piece that every later MVP feature depends on, and doing it alone keeps Docker, ODBC driver and connection-string problems out of the schema and webhook work.

## In scope

1. **`compose.yaml`** at the repo root:
   - A `sqlserver` service using `mcr.microsoft.com/mssql/server:2022-latest` on port 1433.
   - A named volume, so data survives container restarts.
   - A health check that uses the image's `sqlcmd`.
   - A one-shot init service that waits for the health check and creates the `portfull` database only if it doesn't exist yet.
2. **Configuration:**
   - `MSSQL_SA_PASSWORD` and `DATABASE_URL` come from the gitignored `.env`.
   - `.env.example` and the README configuration table get placeholders only, never real values.
3. **`app/database.py`:**
   - Builds a SQLAlchemy engine from `DATABASE_URL`, created lazily on first use so the app still starts without a database.
   - Raises a clear error if `DATABASE_URL` is missing.
   - `check_connection()` runs `SELECT 1`.
4. **Dependencies,** pinned in `app/requirements.txt`:
   - `SQLAlchemy` and `pyodbc`.
   - `python-dotenv`: Flask loads `.env` automatically when it's installed, so variables don't have to be set by hand each session.
5. **Tests:**
   - Unit tests: a missing `DATABASE_URL` gives a clear error, and importing the app doesn't connect to anything.
   - One integration test runs `SELECT 1` against the container. It is skipped with a reason when `DATABASE_URL` isn't set.
6. **Docs:**
   - New `docs/setup.md` covering Docker SQL Server, the ODBC driver and connection-string gotchas, linked from the README's "Running locally".
   - Update the CLAUDE.md §4 structure.

## Out of scope

These are the next features, in order, each in its own PR:

1. **Schema v1:** SQLAlchemy models and the first Alembic migration.
2. **Webhook endpoint:** signature verification and delivery deduplication.
3. **History backfill** through the GitHub REST API.
4. **Status page API** backed by the database, replacing `web/demo-data.js`.
5. **Socket.IO** live updates.
6. **Hosted SQL Server** and deployment.

## Done when

- [x] `docker compose up -d` gives a ready `portfull` database with no manual SQL.
- [x] With `.env` filled in, the integration test connects and runs `SELECT 1`.
- [x] `pytest` passes on a machine without Docker; the integration test is skipped, not failed.
- [x] The app still starts and serves the sample-data page with no database running, so interviewers can run it without Docker.
- [x] No secrets in Git; every new variable is in `.env.example` and the README configuration table.

## Gotchas to handle

- **Encryption:** ODBC Driver 18 encrypts by default, and the local container's certificate is self-signed. The local `DATABASE_URL` therefore needs `TrustServerCertificate=yes`. The hosted database won't need it.
- **SA password set once:** `MSSQL_SA_PASSWORD` applies only when the data volume is first created. Changing it later needs `docker compose down -v`, which deletes the data.
- **SA password:** SQL Server requires 8+ characters drawn from 3 of 4 types (upper case, lower case, digits, symbols). Letters and digits alone avoid URL-encoding the password inside `DATABASE_URL`.
- **Architecture:** SQL Server images are x64 only. That's fine on this machine; Apple Silicon users need Docker Desktop's Rosetta emulation.
- **Login:** the SA login is for local development only. The hosted database gets its own login later.

## Notes

- This PR covers the connection only. Models come in the next PR, on their own branch.

## Found during implementation

- **`localhost` doesn't work in `DATABASE_URL` on Windows.** It resolves to IPv6 `::1` first, and the container is published on IPv4 `127.0.0.1` only, so the ODBC driver timed out. The URL uses `127.0.0.1`.
- **`docker compose up -d --wait` exits with 1,** because the one-shot `create-database` service exits by design. The docs use `docker compose up -d`, then `docker compose ps -a`.
- **Python 3.11+ is now required:** SQLAlchemy 2.1.10 and pyodbc 5.5.0 need it. The README prerequisite was updated.
- **The SA password is set once.** Changing it later fails the health check ("Password did not match"); this was verified and documented in `docs/setup.md`.
