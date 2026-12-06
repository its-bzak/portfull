# Local development setup

The status page runs without any of this; see [Running locally](../README.md#running-locally) in the README. This guide sets up what database work needs: Microsoft SQL Server running locally in Docker, the app connected to it, and its tables and demo data created.

## Prerequisites

- **Docker Desktop** (Windows, macOS) or Docker Engine with Compose (Linux).
  - The SQL Server image is x64 only. On Apple Silicon, turn on "Use Rosetta for x86_64/amd64 emulation" in Docker Desktop's settings.
- **Microsoft ODBC Driver 18 for SQL Server**, which `pyodbc` uses to talk to SQL Server.
  - Windows: download it from Microsoft. To check whether it's installed, run `Get-OdbcDriver -Name "ODBC Driver 18*"` in PowerShell.
  - macOS and Linux: install `unixODBC` and `msodbcsql18` with your package manager, following Microsoft's instructions.
- The Python environment from the README, with `pip install -r app/requirements.txt` run.

## 1. Configure `.env`

Copy the example file. The copy is gitignored, so your password stays out of Git.

```bash
cp .env.example .env          # PowerShell: Copy-Item .env.example .env
```

Then set two values in `.env`. You don't look these up anywhere: you make up the password, and the URL is built from it.

- `MSSQL_SA_PASSWORD`: a new password for the local SQL Server `sa` login. SQL Server requires 8+ characters with at least three of upper case, lower case, digits and symbols. Use **letters and digits only**, so the password can go into the URL below unchanged. To generate one, run this with the virtual environment active. It works in PowerShell, Command Prompt and bash; run it again if the result has no digit.

  ```bash
  python -c "import secrets, string; print(''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(20)))"
  ```

- `DATABASE_URL`: replace `<password>` in the example URL with the same password.

```
MSSQL_SA_PASSWORD='YourPasswordHere1'
DATABASE_URL='mssql+pyodbc://sa:YourPasswordHere1@127.0.0.1:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes'
```

Keep exactly one `'` at each end of each value. Save `.env` before step 2: SQL Server keeps the password it was first started with.

`flask run` and the tests load `.env` automatically; Docker Compose reads it too.

## 2. Start SQL Server

From the repository root:

```bash
docker compose up -d
```

The first run downloads the SQL Server image, which takes about 2 GB on disk. Compose then starts SQL Server, waits until it accepts logins, and runs a one-off `create-database` step that creates the `portfull` database if it doesn't exist yet. After the download, this usually takes under 30 seconds.

Check that it worked:

```bash
docker compose ps -a
```

`sqlserver` should be `Up (healthy)`, and `create-database` should be `Exited (0)`. Exited is expected: it's a one-off step.

## 3. Create the tables

From the repository root:

```bash
alembic upgrade head
```

Alembic applies every migration in `migrations/versions/` that the database hasn't had yet, so it's safe to run whenever you pull new changes. It reads `DATABASE_URL` from `.env` like the app does. `alembic current` shows which migration the database is at.

## 4. Add the demo project

```bash
flask --app app/app.py seed-demo
```

This adds the Acme Bakery demo project: its milestones, latest progress note and next steps. It doesn't add repositories or activity, which come from real GitHub repositories. Running it again changes nothing.

## 5. Check everything works

```bash
pytest -m database
```

This runs only the tests that need SQL Server. They connect with `DATABASE_URL`, check that the schema matches the models, and test the tables' constraints. Each test runs in a transaction that's rolled back, so your data is left as it was. A plain `pytest` runs them too whenever `DATABASE_URL` is set, and skips them when it isn't.

## Optional: browse the database

Any SQL Server client can connect while the container is running. In SQL Server Management Studio (SSMS), use these settings in the Connect dialog:

| Field | Value |
|---|---|
| Server Name | `127.0.0.1,1433`: a comma before the port, and no instance name such as `\SQLEXPRESS` |
| Authentication | SQL Server Authentication |
| User Name | `sa` |
| Password | The `MSSQL_SA_PASSWORD` value from `.env`, without the quotes |
| Encrypt | Mandatory |
| Trust Server Certificate | Checked: the local container uses a self-signed certificate |

Then open **Databases → portfull** in Object Explorer. If SSMS lists a local instance such as `SQLEXPRESS`, that's a separate SQL Server installed on your machine, not the one in Docker.

## Everyday commands

| Command | What it does |
|---|---|
| `docker compose up -d` | Start SQL Server (safe to run when it's already running) |
| `docker compose down` | Stop it; the data is kept in a Docker volume |
| `docker compose down -v` | Stop it and **delete all data**, including the `sa` password |
| `docker compose logs sqlserver` | Show SQL Server's log |
| `alembic upgrade head` | Apply new migrations |
| `alembic downgrade -1` | Undo the latest migration (its tables' data is lost) |
| `alembic revision --autogenerate -m "add x to y"` | Draft a migration from changes to `app/models.py`. Read and edit it before committing; see `migrations/README` |
| `alembic check` | Report whether the database matches `app/models.py` |

## Troubleshooting

**`required variable MSSQL_SA_PASSWORD is missing a value`**
`.env` is missing or `MSSQL_SA_PASSWORD` is empty. Set it as in step 1.

**`dependency failed to start: container … is unhealthy`, and the log shows `Login failed for user 'sa'. Reason: Password did not match`**
You changed `MSSQL_SA_PASSWORD` after the first start. SQL Server sets the `sa` password only when its data volume is created, so later changes are ignored. Either put the original password back, or reset the database with `docker compose down -v` and start again. The reset **deletes all data**.

**SSMS or another client says `Login failed for user 'sa'`**
The password it sent doesn't match the one SQL Server was started with; `docker compose logs sqlserver` shows `Reason: Password did not match`. Paste the `MSSQL_SA_PASSWORD` value from `.env` without its quotes. If `.env` changed (or was saved) after the first start, SQL Server still has the earlier password: see the previous entry.

**`unexpected character "+" in variable name`, or python-dotenv says it `could not parse statement`**
A value in `.env` has extra quotes, for example `DATABASE_URL=''mssql+pyodbc://…''`. Keep exactly one `'` at each end. Compose's message repeats the whole line, password included, so don't paste it into an issue or a chat.

**Tests fail with `The database schema is out of date`, or a command fails with `Invalid object name 'projects'`**
The database is missing migrations: run `alembic upgrade head`. After `docker compose down -v` the database starts empty, so run it again then.

**`sqlserver` exits soon after starting**
Run `docker compose logs sqlserver`. The most common cause is a password that doesn't meet SQL Server's complexity rules.

**Tests or commands fail with `TCP Provider: The wait operation timed out` or `actively refused`**
- Check that `DATABASE_URL` uses `127.0.0.1`, not `localhost`. On Windows, `localhost` resolves to IPv6 first, and Compose publishes the port on IPv4 `127.0.0.1` only. It's bound to localhost so the `sa` login isn't reachable from your network.
- Check that SQL Server is running and healthy: `docker compose ps -a`.

**Starting fails with an error saying port 1433 is already in use or not available**
Something else is listening on port 1433, usually a SQL Server installed directly on the machine. Stop that service, or change the left-hand port in `compose.yaml` and in `DATABASE_URL`. A named SQL Server Express instance, such as `SQLEXPRESS`, normally uses a different port and doesn't conflict.

**`Data source name not found and no default driver specified` (Windows) or `Can't open lib 'ODBC Driver 18 for SQL Server'` (macOS, Linux)**
ODBC Driver 18 isn't installed, or `DATABASE_URL` names a different driver. Install it (see Prerequisites) or match the `driver=` part of the URL to an installed driver.

**Certificate errors, such as "the certificate chain was issued by an authority that is not trusted"**
The local container uses a self-signed certificate, so the local URL needs `TrustServerCertificate=yes`. Don't use that setting for a hosted database.
