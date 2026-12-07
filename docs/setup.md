# Local development setup

The status page runs without any of this; see [Running locally](../README.md#running-locally) in the README. This guide sets up what database and webhook work needs: Microsoft SQL Server running locally in Docker, the app connected to it, its tables and demo data created, and signed webhook deliveries sent to the local server.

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

- `DATABASE_URL`: replace `<MSSQL_SA_PASSWORD>` in the example URL with the same password.

```
MSSQL_SA_PASSWORD='YourPasswordHere1'
DATABASE_URL='mssql+pyodbc://sa:YourPasswordHere1@127.0.0.1:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes'
```

Keep exactly one `'` at each end of each value. Save `.env` before step 2: SQL Server keeps the password it was first started with.

The app, the `flask` commands and the tests load `.env` automatically; Docker Compose reads it too.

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

This runs only the tests that need SQL Server. They connect with `DATABASE_URL`, check that the schema matches the models, and test the tables' constraints and webhook storage. Each test runs in a transaction that's rolled back, so your data is left as it was. A plain `pytest` runs them too whenever `DATABASE_URL` is set, and skips them when it isn't.

Then start the app with `python app/app.py` and open http://127.0.0.1:5000. The page now shows the demo project from the database: the same milestones and note as the sample data, without the "Sample data" tag, and no activity until a repository is connected. The header shows "Live" once the page is connected for live updates. If it says "We couldn't load this project", the terminal running the app logs why.

`python app/app.py` runs Flask's development server with Socket.IO, in debug mode, at http://127.0.0.1:5000. `flask --app app/app.py run` also works, but its server has no WebSocket support, so live updates fall back to long-polling.

## 6. Receive webhooks locally

GitHub delivers activity to `POST /webhooks/github`. Every delivery must be signed with a secret shared with GitHub, and only deliveries from repositories connected to a project are stored. Until a tunnel lets GitHub reach your machine (a later task), you can send signed test deliveries to the local server yourself.

### Set the webhook secret

Generate a long random secret:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Put it in `.env`:

```
GITHUB_WEBHOOK_SECRET='the-generated-value'
```

When you add the webhook on GitHub, enter the same value as its secret, and choose `application/json` as its content type. Restart the app after changing `.env`: it reads the file only at startup. Without a secret, the endpoint refuses every delivery.

### Connect a repository

```bash
flask --app app/app.py connect-repo OWNER/NAME --github-id 123456789 --display-name "Website"
```

- **`--github-id`:** the `id` field at `https://api.github.com/repos/OWNER/NAME`. Webhooks are matched on it, because it stays the same when a repository is renamed or transferred. Leave it out to have it looked up on GitHub; only then, or with `--backfill` (step 7), does `connect-repo` call GitHub.
- **`--display-name`:** what the client sees next to the repository's activity.
- **`--project`:** the project's slug. It defaults to `acme-bakery`, the demo project from step 4.

### Send a test delivery

The payloads in `app/tests/payloads/` come from a placeholder repository, `octo-org/website`, with GitHub ID `9000000000101`. Connect it, then start the app, which logs each delivery's outcome and how long it took.

```bash
flask --app app/app.py connect-repo octo-org/website --github-id 9000000000101 --display-name "Website (test)"
python app/app.py
```

Open http://127.0.0.1:5000 and keep it open: deliveries will appear there as they're stored. In a second terminal, activate the virtual environment, start `python` from the repository root, and paste this:

```python
import hashlib, hmac, os, urllib.error, urllib.request, uuid
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()  # reads GITHUB_WEBHOOK_SECRET from .env, like the app

def send(event, payload_file, delivery_id=None):
    body = Path(payload_file).read_bytes()
    delivery_id = delivery_id or str(uuid.uuid4())
    secret = os.environ["GITHUB_WEBHOOK_SECRET"].strip().encode()
    request = urllib.request.Request(
        "http://127.0.0.1:5000/webhooks/github",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest(),
        },
    )
    try:
        with urllib.request.urlopen(request) as response:
            print(response.status, response.read().decode().strip())
    except urllib.error.HTTPError as error:
        print(error.code, error.read().decode().strip())
    return delivery_id

delivery = send("push", "app/tests/payloads/push.json")
```

It prints `200 {"activity":1,"status":"stored"}`. Then try these:

| Call | Response |
|---|---|
| `send("push", "app/tests/payloads/push.json", delivery)`: the same delivery again | `200 {"status":"duplicate"}` |
| `send("push", "app/tests/payloads/push.json")`: the same event under a new delivery ID | `200 {"activity":0,"status":"stored"}`: the event is already stored |
| `send("pull_request", "app/tests/payloads/pull_request_closed_merged.json")` | `200 {"activity":1,"status":"stored"}` |
| `send("ping", "app/tests/payloads/ping.json")` | `200 {"reason":"ping","status":"ignored"}` |

The other payloads are `pull_request_opened.json` (event `pull_request`), `issues_opened.json` and `issues_closed.json` (event `issues`), and `workflow_run_completed.json` (event `workflow_run`).

Each stored event appears on the open Acme Bakery page right away, highlighted, without a reload, and "Website (test)" is listed under Parts. A `workflow_run` updates the Parts row's checks. Duplicate and ignored deliveries change nothing. If the app stops, the header shows "Reconnecting…". When the app is back, the page reloads the project, so it also shows anything stored in the meantime.

### Send a developer update

The developer writes updates for the client as comments on a GitHub issue labelled `client-updates`, each starting with `/update`. The `issue_comment_*.json` payloads are one such comment on issue #3. Send them in order, with the Acme Bakery page open:

| Call | Response | On the page |
|---|---|---|
| `send("issue_comment", "app/tests/payloads/issue_comment_created.json")` | `200 {"activity":0,"status":"stored"}` | The message appears at the top of "Updates from your developer", highlighted |
| `send("issue_comment", "app/tests/payloads/issue_comment_edited.json")` | the same | The message changes in place |
| `send("issue_comment", "app/tests/payloads/issue_comment_deleted.json")` | the same | The message is gone |

A comment counts only when all of these hold:
- it's on an issue labelled `client-updates`, not on a pull request;
- it starts with `/update` (in any case), followed by the message;
- its author can write to the repository: `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR`.

Anything else is `ignored`, with the reason. Editing `/update` out of a comment removes its message. The app's log line for a delivery ends with "notes changed" when the page's updates changed; it never contains the message.

### Writing updates on a real repository

1. Add **Issue comments** to the repository webhook's events, alongside Pushes, Pull requests, Issues and Workflow runs. The Playground's webhook stays on Issues only ([playground.md](playground.md)).
2. Create the label, then the issue with the label already on it. An issue that carries the label when it's opened stays out of Recent activity; one labelled later shows there once.

   ```bash
   gh label create client-updates --repo OWNER/NAME --description "Comments starting with /update appear on the client's status page"
   gh issue create --repo OWNER/NAME --label client-updates --title "Updates for the client" --body "Comments that start with /update appear on the client's status page."
   ```

3. Post each update as a comment on that issue:

   ```bash
   gh issue comment NUMBER --repo OWNER/NAME --body "/update Card payments work now. Try an order!"
   ```

The page shows the message as plain text with its line breaks, under your GitHub username, and doesn't render Markdown. Comments posted before the issue had its label aren't loaded. Removing the label leaves the messages already shown.

The endpoint's other answers:

| Status | When |
|---|---|
| 200 `ignored`, with a `reason` | A `ping`, an event or action that isn't shown to clients, or a repository that isn't connected. The delivery is still recorded. |
| 401 | The signature is missing or doesn't match. |
| 400 | `X-GitHub-Delivery` isn't a UUID, `X-GitHub-Event` is missing, the body isn't a JSON object, or the payload lacks a field its event always has. |
| 415 | The body isn't `application/json`. |
| 413 | The body is over GitHub's 25 MB cap. |
| 500 | `GITHUB_WEBHOOK_SECRET` or `DATABASE_URL` isn't set, or the database failed. Nothing is stored, so the delivery can be sent again. |

### Remove the test repository

When you're done, remove the placeholder repository. There's no command for this yet, so run this in SSMS or any SQL client:

```sql
DELETE FROM repositories WHERE github_id = 9000000000101;
```

Its activity is deleted with it. Messages from `/update` comments belong to the project, not the repository, so remove the test comment's message too:

```sql
DELETE FROM progress_notes WHERE github_comment_id = 9000000000501;
```

The rows in `webhook_deliveries` can stay: they're only used to recognise redeliveries.

To remove only some activity, use `flask --app app/app.py list-activity --project acme-bakery`, then `remove-activity` with the IDs it shows.

## 7. Backfill a real repository

Webhooks only report new events, so a newly connected repository's page starts empty. The backfill loads its recent history once, through GitHub's REST API, with no webhook or tunnel:
- **What it loads:** the 50 newest events among its pull requests (ready for review, merged), issues (opened, resolved) and CI runs on the default branch; the checks state the newest run left; and the developer's `/update` comments on its `client-updates` issue.
- **How:** each one is translated exactly as its webhook would have been, with the same title and key. So running it again adds nothing, and a later webhook for a backfilled event adds nothing.
- **What it doesn't load:** pushes. GitHub's REST API keeps no push history, so "changes saved" starts from the connection.

Connect and backfill in one go. The GitHub ID is looked up:

```bash
flask --app app/app.py connect-repo OWNER/NAME --display-name "Website" --backfill
```

Or backfill a repository that's already connected, at any time:

```bash
flask --app app/app.py backfill OWNER/NAME
```

```text
Backfilled octo-org/website: 37 new items (13 already there), 2 updates from the developer, checks passing.
Used 6 GitHub API requests without a token; GitHub allows 60 an hour. Set GITHUB_TOKEN for 5,000.
Pages already open show it when they reload or reconnect.
```

Notes:
- **Everything is read from GitHub before anything is stored,** so a GitHub error (the rate limit, a missing repository) changes nothing.
- **It runs in its own process,** so open pages see the new items when they reload, not live.
- **Any GitHub Actions workflow on the default branch counts as a CI run,** including a bot's, such as the Playground's: each completed run shows as "Automated checks passed", as its webhook would.
- **To remove a backfilled repository,** follow [Remove the test repository](#remove-the-test-repository) with its GitHub ID. Its `/update` messages belong to the project, so delete those too.

### A GitHub token (optional)

Public repositories need no token: GitHub allows 60 unauthenticated requests an hour, and a backfill takes about 6. For more, or for a private repository, create a fine-grained personal access token:

1. On GitHub: **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. **Expiration:** 90 days or less. **Repository access:** "Public repositories" (read-only). For a private repository, choose "Only select repositories", then the read-only permissions **Issues**, **Pull requests** and **Actions**.
3. Put it in `.env` as `GITHUB_TOKEN='...'`. Never commit it, paste it into a command line or print it.

The token is sent only to `https://api.github.com/`, and Portfull never prints it, even in error messages. An expired or revoked token gets a message saying so.

## Optional: a local Playground

The hosted Playground ([playground.md](playground.md)) shows issues opened on a public repository. To work on its page locally, without GitHub, give your database a Playground and connect the placeholder repository to it instead of to Acme Bakery. If it's connected already, remove it first, as in [Remove the test repository](#remove-the-test-repository).

```bash
flask --app app/app.py seed-playground
flask --app app/app.py connect-repo octo-org/website --github-id 9000000000101 --display-name "Playground" --project playground
python app/app.py
```

Open http://127.0.0.1:5000/projects/playground. It shows "Try it live", whose link goes to the placeholder repository's new-issue form (which doesn't exist on GitHub), and no Progress block.

A playground shows only the last 24 hours, so a test issue needs a current time. The payload files have fixed past times, so they would disappear from the page on reload. In the Python session from [Send a test delivery](#send-a-test-delivery), add this:

```python
import json, tempfile
from datetime import UTC, datetime

def send_issue(number, title):
    payload = json.loads(Path("app/tests/payloads/issues_opened.json").read_text(encoding="utf-8"))
    payload["issue"].update(number=number, title=title, created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as file:
        json.dump(payload, file)
    return send("issues", file.name)

send_issue(101, "Hello from my machine")
```

"Added to the list: Hello from my machine" appears on the open page. Each issue needs its own number; the same number again is already stored. A page left open keeps at most 50 items.

When you're done, remove the placeholder repository as above, and the Playground project with `DELETE FROM projects WHERE slug = 'playground';` (its note and next steps go with it).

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
| `python app/app.py` | Start the app with live updates at http://127.0.0.1:5000 |
| `flask --app app/app.py connect-repo OWNER/NAME [--github-id ID] --display-name NAME [--backfill]` | Connect a GitHub repository to a project, so its webhook deliveries are stored; with `--backfill`, also load its history |
| `flask --app app/app.py backfill OWNER/NAME` | Load a connected repository's recent history from GitHub (safe to run again; step 7) |
| `flask --app app/app.py seed-playground` | Add the Playground project (safe to run again) |
| `flask --app app/app.py list-activity [--project SLUG] [--hours N]` | List a project's recent activity with IDs; the Playground's last 24 hours by default |
| `flask --app app/app.py remove-activity ID...` | Remove those activity items; all of them, or none if an ID is unknown |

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

**Every webhook delivery gets `401 {"error": "invalid signature"}`**
The secret that signed the delivery isn't the one the server has. Check that `GITHUB_WEBHOOK_SECRET` in `.env` matches the webhook's secret on GitHub exactly, then restart the app, which reads `.env` only at startup. The body must also arrive exactly as it was signed: a tool that reformats the JSON breaks the signature.

**Webhook deliveries get `500 {"error": "webhooks are not configured on this server"}`**
`GITHUB_WEBHOOK_SECRET` is missing or blank in `.env`, or the app was started before it was set. Set it as in step 6 and restart the app.

**Webhook deliveries are `ignored` with `"reason": "repository not connected"`**
Connect the repository with `connect-repo` (step 6). A repository connected by name gets its GitHub ID looked up; one connected with `--github-id` must have the right ID.

**The browser's Network tab shows repeated `socket.io` requests with `transport=polling`, and no WebSocket**
The app was started with `flask run`, whose server has no WebSocket support. Live updates still arrive, over long-polling. Start the app with `python app/app.py` to use a WebSocket, as production does.

**GitHub shows `415` for its deliveries**
The webhook's content type on GitHub is `application/x-www-form-urlencoded`. Edit the webhook and choose `application/json`.
