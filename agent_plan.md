# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Host Portfull on Azure: the app in a container on Azure Container Apps, the database on Azure SQL Database
**Branch:** `feature/azure-hosting`, created from `feature/status-page-api` at `a50d0d1`, because it deploys that work. Merge `main` into it once the status page API PR is merged.
**Status:** Decisions confirmed by the user on 2026-12-06. All slices are done: the app is live at https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io, and `docs/deploy.md` and ADR 0001 describe it. Next: the user pushes the branch and opens the PR into `main`.
**Last updated:** 2026-12-06

## Goal

A public HTTPS URL serves the status page with the demo project's data from a hosted SQL Server, and GitHub can deliver webhooks to it. That ticks two MVP roadmap items: "Deploy a working hello-world application" and "Provision a hosted SQL Server instance".

It also tests the risky parts early:
- the ODBC driver inside a Linux container;
- an always-running process that answers webhooks within GitHub's 10 seconds;
- WebSocket-capable ingress and a single app process, ready for the Socket.IO feature that comes next.

**Cost matters.** This is a résumé project that earns nothing, so it uses the cheapest setup that still works properly. The target is about $10 a month, after the free trial's credit.

## Why Container Apps, not App Service

Option A, chosen on 2026-12-06, was App Service (B1 Linux) plus Azure SQL. It hit three blocks in this free-trial subscription:
- **Quota:** App Service quota is 0 for every tier, even F1, in Central US. In West US 3 it's 0 and can't be adjusted.
- **No quota requests:** the free trial can't request quota (the portal wanted a paid support plan). The CLI refused with `MFARequired` until the user turned on MFA.
- **No upgrade yet:** the trial can't be upgraded to pay-as-you-go until its first billing cycle ends.

Container Apps has its own quota. Central US allows one managed environment, and none was in use. It runs the same image. The user chose it on 2026-12-06. App Service remains an option once the subscription is pay-as-you-go.

## Architecture

```text
GitHub ──webhooks──►  Container Apps environment portfull-env (Consumption, no environment fee)
Browser ──HTTPS────►  └─ container app portfull: 0.25 vCPU, 0.5 GiB, exactly 1 replica
                         ghcr.io/its-bzak/portfull:<git sha>
                         gunicorn, one worker ─► Flask app (app/app.py)
                                  │  ODBC Driver 18, encrypted
                                  V
                      Azure SQL Database: Basic, 5 DTU, 2 GB
                                  ▲
Your machine ── alembic upgrade head, seed-demo, connect-repo
                (admin login, through a firewall rule for your IP, added only while needed)
```

| Resource | Name | Tier | About per month |
|---|---|---|---|
| Resource group | `portfull-rg` (Central US) | | free |
| Container Apps environment | `portfull-env` | Consumption only, no dedicated profiles | free |
| Container app | `portfull` | 0.25 vCPU, 0.5 GiB, min = max = 1 replica | $4–5 when mostly idle |
| Log Analytics workspace | created with the environment | 30-day retention, daily ingestion cap | free at this volume |
| Azure SQL logical server | `portfull-sql-m878gr` | | free |
| Azure SQL database | `portfull` | Basic: 5 DTU, 2 GB, 7-day point-in-time restore | $4.90 |
| Container image | `ghcr.io/its-bzak/portfull` | public GitHub Container Registry package | free |

That comes to **about $10 a month**, before tax. How the app's share works out (Central US list prices, from the Retail Prices API, 2026-12-06):
- vCPU costs $0.000024 a second when active and $0.000003 when idle. Memory costs $0.000003 per GiB-second.
- Every subscription gets 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests free each month.
- One replica at 0.25 vCPU and 0.5 GiB uses about 657,000 vCPU-seconds and 1,314,000 GiB-seconds a month.
- Mostly idle, that's about $1.40 for CPU plus $2.90 for memory. A replica counts as idle when it's serving no requests and stays under 0.01 vCPU and 1,000 bytes a second.
- If it were busy all month, the CPU part would rise to about $11.
- The trial's $200 credit covers everything until about 2027-01-05.

## Decisions (confirmed by the user on 2026-12-06)

These are settled; implement them as written.

1. **Region: Central US,** for everything. The user first chose East US 2, but this free trial can't create Azure SQL there or in East US: "Provisioning is restricted in this region". Central US, West US 3 and Canada East accepted it.
2. **Hosting: Azure Container Apps, at the cheapest setting that still works properly.**
   - A Consumption-only environment, so there's no environment fee.
   - The app runs at 0.25 vCPU and 0.5 GiB.
   - **Exactly one replica** (min = max = 1):
     - one replica, so there's no cold start, and webhooks are answered fast;
     - no more than one, because Flask-SocketIO needs a single process. More replicas would need a message queue.
   - Scaling to zero would save about $4 a month, but each cold start takes several seconds, and that risks GitHub's 10-second webhook limit.
   - Single revision mode: a deploy replaces the running revision once the new one is ready.
3. **Container registry: GHCR, with a public image.** It's free, and Container Apps pulls it without credentials. The image holds no secrets.
4. **Database logins: two SQL logins.**
   - **The server admin,** used only from your machine, for migrations and the CLI commands.
   - **A contained user, `portfull_app`,** with read and write rights only, for the app.
   - A managed identity, which is passwordless, is a V1 candidate.
5. **Migrations and CLI commands run from your machine,** before any deploy that needs them. The app login then needs no schema rights, and a failed migration can't stop the container from starting.
6. **Network: Azure SQL allows Azure services,** the `0.0.0.0` rule, plus your IP only while you work.
   - Container Apps' outbound IP addresses "might change over time" (Microsoft's wording), so a firewall rule for the app's own addresses wouldn't last.
   - A fixed address needs a NAT gateway, about $35 a month. A private endpoint costs about $8 a month. Both need the environment in a virtual network, which is fixed when an environment is created, so either means recreating the environment and a new default URL. Both are out of scope for the MVP; the private endpoint is the V1 candidate.
   - What still protects the database: TLS, a 32-character password, and an app login that can't change the schema.
7. **Secrets: Container Apps secrets.** The environment variables `DATABASE_URL`, `GITHUB_WEBHOOK_SECRET` and `SECRET_KEY` reference them with `secretref:`.
   - Claude sets them from `.env.azure` through a temporary YAML file that's deleted afterwards. No value is typed or printed.
   - Key Vault references are a V1 candidate.
8. **Logs: Log Analytics,** with 30-day retention and a small daily ingestion cap, so logging can't add surprise cost. The live log stream works too.
9. **Deploys: manual, from documented commands.**
   - Each image is tagged with its Git commit SHA, never `latest`. Deploying is `az containerapp update --image ghcr.io/its-bzak/portfull:<sha>`, and rolling back is the previous tag.
   - CI/CD with GitHub Actions is on the V1 roadmap.
10. **Hostname: Container Apps' default** (`portfull.<environment id>.centralus.azurecontainerapps.io`), with HTTPS from the platform. A custom domain can come later.

## What the user sets up (done 2026-12-06)

- **An Azure free account** with MFA. The CLI token now carries `mfa`.
- **A budget:** $30 a month, at the billing-account scope.
- **The Azure CLI,** signed in.
- **A GitHub classic token** with only `write:packages`. Docker is logged in to `ghcr.io` with it.
- **`.env.azure`,** gitignored. It holds:
  - `DATABASE_URL`, the admin;
  - `APP_DATABASE_URL`;
  - `APP_GITHUB_WEBHOOK_SECRET`;
  - `APP_SECRET_KEY`.

  Generated by Claude's scripts, with nothing printed. The user copies them into a password manager.
- **Still to do:** upgrade the trial to pay-as-you-go once its first billing cycle ends, around 2027-01-05. If the trial isn't upgraded, the subscription and the demo are switched off.

## Slices (one commit each)

1. **This plan.**
2. **Container image.** Done; see "Slice 2 results".
3. **Azure SQL.** Done; see "Slice 3 results".
4. **Container Apps:**
   - Create the environment `portfull-env`: Consumption, Central US, with its Log Analytics workspace. Then set the workspace's retention and daily cap.
   - Create the app `portfull` from `ghcr.io/its-bzak/portfull:4f2e253` with:
     - external ingress on target port 8000, HTTPS only;
     - 0.25 vCPU and 0.5 GiB;
     - min and max replicas of 1, in single revision mode;
     - the three secrets and the environment variables that reference them.
   - Add the SQL firewall rule that allows Azure services.
5. **Verify,** with everything in "Done when". Then remove the `dev-machine` firewall rule.
6. **Docs:**
   - **`docs/deploy.md`:** first-time setup, redeploying, rolling back, adding your IP for maintenance, logs, costs, and the trial upgrade.
   - **ADR `docs/decisions/0001-host-on-azure-container-apps.md`:** App Service, why it was blocked, Container Apps, and the trade-offs.
   - **README:** the two roadmap ticks, a "Hosting" design-decision row, the demo link, and production configuration.
   - **CLAUDE.md:**
     - §1, the status;
     - §2, infrastructure;
     - §4, the new files;
     - §5, the Docker and deploy commands;
     - §11, the gotchas that will last.
   - **`repository.md` and `session_memory.md`.**

## Done when

- [x] The image builds on this machine. On the Compose network, it serves the page with data from the local SQL Server and stores a signed delivery.
- [x] `https://<app host>/` redirects to `/projects/acme-bakery`, which shows the seeded demo from Azure SQL without the "Sample data" tag. It renders in Chrome at 1280 and 390 px with no overflow and no script errors.
- [x] A signed `ping` to `https://<app host>/webhooks/github` gets 200 `ignored`, and a wrong signature gets 401.
- [x] The app connects as `portfull_app`, which can't change the schema. Its `CREATE TABLE` fails; this was checked in slice 3.
- [x] Exactly one replica runs, with external HTTPS ingress, and secrets are referenced, not stored as plain environment variables.
- [x] The container logs show requests and no secrets.
- [x] Azure SQL's firewall holds only the Azure-services rule; `dev-machine` is removed.
- [x] A budget alert exists.
- [x] `pytest` passes, both with and without the local database: 268 passed with SQL Server; 214 passed and 54 skipped with `DATABASE_URL` blank (2026-12-06).
- [x] The docs from slice 6 are written.

## Slice 2 results (2026-12-06)

- **The image:** `portfull:dev`, 270 MB.
  - `pyodbc.drivers()` lists `ODBC Driver 18 for SQL Server`, and `ldd` finds no missing libraries.
  - It runs as UID 10001.
  - It holds only `app/` (without its tests) and `web/`: no `.env` and no virtual environment.
- **On the Compose network against the local SQL Server:**
  - The API returns the seeded demo, and an unknown slug gets 404.
  - Signed push, pull request and CI deliveries were stored.
  - In headless Chrome at 1280 and 390 px, the page showed them, with no overflow and no script errors.
- **Without `DATABASE_URL`:** the API answers 503, and the page shows the labelled sample data.
- **The container log** shows gunicorn's start and the access log only: no password, webhook secret or `DATABASE_URL`.
- **Tests:** 268 pass with SQL Server. With `DATABASE_URL` blank, 214 pass and 54 are skipped.
- **Pushed** as `ghcr.io/its-bzak/portfull:4f2e253`, and made public by the user. An anonymous manifest pull gets 200.

## Slice 3 results (2026-12-06)

- **Created in Central US:**
  - the resource group `portfull-rg`;
  - the server `portfull-sql-m878gr`, with SQL authentication and minimum TLS 1.2;
  - the database `portfull`: Basic, 5 DTU, 2 GB, locally redundant backups, collation `SQL_Latin1_General_CP1_CI_AS` (the same as the local server).
- **`.env.azure`** was generated with nothing printed. No secret appeared in the Azure CLI's files under `~/.azure`.
- **Migrated and seeded through `dotenv -f .env.azure run --`:**
  - `alembic upgrade head` ran `8b10832b8e63` on the empty database;
  - `alembic check` found no differences;
  - `seed-demo` added Acme Bakery.
- **`portfull_app`:**
  - reads the demo through `load_status_page()`;
  - can insert a delivery (the test was rolled back);
  - gets "permission denied" on `CREATE TABLE`.

## Slices 4 and 5 results (2026-12-06)

- **Created in Central US:**
  - the Log Analytics workspace `portfull-logs`: PerGB2018, 30-day retention, a 0.1 GB daily cap;
  - the environment `portfull-env`: workload profiles, with only the Consumption profile, not zone-redundant. Its default domain is `purplerock-1631c0cd.centralus.azurecontainerapps.io`;
  - the app `portfull`, from `ghcr.io/its-bzak/portfull:4f2e253`:
    - 0.25 vCPU and 0.5 GiB;
    - min and max 1 replica, in single revision mode;
    - external ingress on port 8000, with HTTP redirected to HTTPS;
    - the secrets `database-url`, `github-webhook-secret` and `secret-key`, referenced by `DATABASE_URL`, `GITHUB_WEBHOOK_SECRET` and `SECRET_KEY`. No environment variable holds a plain value;
  - the SQL firewall rule `AllowAllWindowsAzureIps`. `dev-machine` was removed after the checks.
- **The demo:** https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io
- **Checked over HTTPS:**
  - `/` gets 302 to `/projects/acme-bakery`, in 0.3 s.
  - The API returns the seeded Acme Bakery from Azure SQL: 5 milestones, 4 next steps, no activity yet. An unknown slug gets 404.
  - `/index.js` is served as `text/javascript`, and `http://` gets 301 to `https://`.
  - In headless Chrome at 1280 and 390 px: the seeded demo, no "Sample data" tag, no overflow, no console messages.
  - A signed `ping` got 200 `ignored` in 0.18 s, and the app stored its delivery as `portfull_app`. A wrong signature got 401, and nothing was stored. The test delivery was deleted afterwards.
- **Logs:**
  - The console log shows gunicorn's start, with one `gthread` worker, and the access log. The system log shows the revision's events.
  - Neither holds any of the four secrets (the webhook secret, the Flask key and both database passwords), and neither do the Azure CLI's files under `~/.azure`.
  - Console logs reach Log Analytics, in `ContainerAppConsoleLogs_CL`.

## Out of scope

- **Socket.IO:** the next feature. This one only makes sure the ingress and the single process are ready for it.
- **GitHub Actions CI/CD:** a V1 roadmap item.
- **Also deferred:**
  - a custom domain;
  - Key Vault references;
  - a managed identity for the database;
  - a private endpoint for SQL;
  - autoscaling;
  - Application Insights.
- **Registering webhooks on the demo repositories, and the backfill:** those come with the demo repositories feature.
- **Showing delivery outcomes in production logs.** They're logged at INFO, and nothing configures logging under gunicorn. GitHub's "Recent Deliveries" page shows each response, which is enough for the MVP.

## Gotchas

- **`.env` must never get into the image.** `.dockerignore` excludes it, and a test checks that. Under gunicorn nothing loads `.env`; Container Apps passes configuration as environment variables.
- **The CPU architecture:** Container Apps runs amd64 images. This machine is amd64. An ARM Mac would need `--platform linux/amd64`.
- **One gunicorn worker and one replica:** Flask-SocketIO can't share connections across processes. Its docs use `--threads 100` with `simple-websocket`; the Socket.IO feature revisits the thread count.
- **gunicorn 27's control socket:** by default it's created in the user's home directory, and the image's user has none. The image runs with `--no-control-socket`.
- **Changing a secret doesn't restart the app.** Existing revisions keep the old value until a new revision is deployed or the revision restarts.
- **Container Apps' outbound IPs can change,** so the SQL firewall can't pin them (decision 6).
- **Ingress request timeout is 240 seconds.** That's fine for HTTP. Socket.IO's heartbeat, every 25 seconds, keeps WebSockets alive.
- **Azure SQL closes idle connections.** `database.get_engine()` already uses `pool_pre_ping=True`, so stale ones are replaced.
- **The hosted `DATABASE_URL`:** `mssql+pyodbc://portfull_app:<password>@portfull-sql-m878gr.database.windows.net:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes`. A contained user only logs in when the URL names the database. Never log it.
- **Secrets on a command line stay in PowerShell's history** (PSReadLine), and an `&` in a value breaks `az` (a `.cmd` file) on Windows. Pass secrets in files that are deleted afterwards.
- **`az` on Windows is a `.cmd` file.** An `&` in an `az rest --url` is read by cmd.exe, so pass query parameters with `--url-parameters`. Parentheses in `--query` break it too.
- **The demo's lifetime:** a free-account subscription is disabled after 30 days unless it's upgraded to pay-as-you-go.
- **Free trials can't create Azure SQL in some regions,** including East US and East US 2 at the time. Check `Microsoft.Sql/locations/<region>/capabilities`: `reason` says "Provisioning is restricted".
- **A free trial starts with App Service quota 0** for every tier, even F1, at least in Central US and West US 3. Read it at `Microsoft.Web/locations/<region>/providers/Microsoft.Quota/quotas`.
- **Quota requests need an MFA-authenticated sign-in** (`MFARequired`). A CLI token whose `amr` is only `pwd` is refused.
- **Budgets on a Microsoft Customer Agreement** can sit at the billing-account scope. `az consumption budget list` (subscription scope) doesn't show them.
- **`az monitor log-analytics query` needs a CLI extension,** and in a non-interactive shell its install prompt fails. Call the query API through `az rest --resource https://api.loganalytics.io` instead.
- **`az containerapp logs show --type system`** only accepts `--format json`.

## References

- [ODBC Driver for SQL Server on Linux (Debian steps)](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server?view=sql-server-ver17)
- [Container Apps billing](https://learn.microsoft.com/en-us/azure/container-apps/billing): free grants, idle rates
- [Container Apps networking](https://learn.microsoft.com/en-us/azure/container-apps/networking): outbound IPs "might change over time"
- [Container Apps ingress](https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview): WebSockets, the 240-second timeout, HTTPS
- [Container Apps scaling](https://learn.microsoft.com/en-us/azure/container-apps/scale-app)
- [Container Apps secrets](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets)
- [Container Apps log options](https://learn.microsoft.com/en-us/azure/container-apps/log-options)
- [Flask-SocketIO deployment](https://flask-socketio.readthedocs.io/en/latest/deployment.html)
- [Working with the GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Azure SQL Database single database pricing](https://azure.microsoft.com/en-us/pricing/details/azure-sql-database/single/)
- [Avoid charges with your Azure free account](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/avoid-charges-free-account)
