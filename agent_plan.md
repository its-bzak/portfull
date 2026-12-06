# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Host Portfull on Azure: the app in a container on Azure App Service, the database on Azure SQL Database
**Branch:** `feature/azure-hosting`, created from `feature/status-page-api` at `a50d0d1`, because it deploys that work. Merge `main` into it once the status page API PR is merged.
**Status:** The user confirmed the decisions below on 2026-12-06. The region later changed to Central US (see decision 1). Slices 2 (container image) and 3 (Azure SQL) are done. Slice 4 (App Service) is next.
**Last updated:** 2026-12-06

## Goal

A public HTTPS URL serves the status page with the demo project's data from a hosted SQL Server, and GitHub can deliver webhooks to it. That ticks two MVP roadmap items: "Deploy a working hello-world application" and "Provision a hosted SQL Server instance".

It also tests the risky parts early:
- the ODBC driver inside a Linux container;
- an always-on process that answers webhooks within GitHub's 10 seconds;
- WebSockets switched on, ready for the Socket.IO feature that comes next.

Hosting option A was chosen on 2026-12-06: App Service (B1 Linux) running a container, plus Azure SQL Database (Basic). `session_memory.md`, under "Hosting options", says why.

## Architecture

```text
GitHub ──webhooks──►  App Service: B1 Linux, Always On, WebSockets on, HTTPS only
Browser ──HTTPS────►  └─ container ghcr.io/its-bzak/portfull:<git sha>
                         gunicorn, one worker ─► Flask app (app/app.py)
                                  │  ODBC Driver 18, encrypted
                                  V
                      Azure SQL Database: Basic, 5 DTU, 2 GB
                                  ▲
Your machine ── alembic upgrade head, seed-demo, connect-repo
                (admin login, through a firewall rule for your IP)
```

| Resource | Proposed name | Tier | About per month |
|---|---|---|---|
| Resource group | `portfull-rg` | | free |
| App Service plan | `portfull-plan` | Linux B1: 1 core, 1.75 GB | $13 (list price; check Central US in the pricing calculator) |
| Web app | `portfull` | runs the container | included in the plan |
| Azure SQL logical server | `portfull-sql-m878gr` (must be globally unique) | | free |
| Azure SQL database | `portfull` | Basic: 5 DTU, 2 GB, 7-day point-in-time restore | $4.90 |
| Container image | `ghcr.io/its-bzak/portfull` | public GitHub Container Registry package | free |

That comes to **about $18 a month**, before tax. The Azure free account's $200 credit covers the first 30 days.

## Decisions (confirmed by the user on 2026-12-06)

These are settled; implement them as written.

1. **Region: Central US,** for both resources. GitHub's webhooks and most visitors come from the US.
   - The user first chose East US 2. But Azure SQL is restricted there for this free-trial subscription: "Provisioning is restricted in this region". It's restricted in East US too.
   - Of the North American regions, only Central US, West US 3 and Canada East accepted SQL Basic, and all three offer Linux B1.
   - The user chose Central US on 2026-12-06.
2. **Container registry: GitHub Container Registry (GHCR), with a public image.**
   - It's free, and App Service can pull a public image without credentials.
   - The image holds no secrets, since they're app settings, and the repository is public anyway.
   - The alternative is Azure Container Registry Basic. It costs about $5 a month more; in return, `az acr build` builds in the cloud, and the web app could pull with a managed identity.
3. **Database logins: two SQL logins.**
   - **The server admin,** used only from your machine, for migrations and the CLI commands.
   - **A contained database user, `portfull_app`,** with read and write rights only, for the app. A compromised app then can't drop or change tables.
   - The alternative is a managed identity for the app: passwordless, with Microsoft Entra authentication. It needs more setup, so it's a V1 candidate.
4. **Migrations and CLI commands run from your machine** (`alembic upgrade head`, `seed-demo`, `connect-repo`), before any deploy that needs them.
   - The app login then doesn't need schema rights.
   - The container doesn't fail to start because a migration failed.
   - `seed-demo` and `connect-repo` have to run from your machine anyway: a custom container has no shell unless SSH is built in.
   - The alternative, running `alembic upgrade head` at container start, gives the app schema rights.
5. **Network: the Azure SQL firewall allows only the web app's possible outbound IP addresses,** plus your IP while you work.
   - The alternative, "Allow Azure services and resources to access this server", admits every Azure customer's IP addresses, not just yours.
   - A private endpoint with VNet integration is the tightest option, but it adds cost and setup. Out of scope.
6. **Deploys: manual, from documented commands.**
   - Each image is tagged with its Git commit SHA, never `latest`. That shows what's running, and rolling back is setting the previous tag.
   - CI/CD with GitHub Actions is on the V1 roadmap.
7. **Hostname: the secure unique default hostname,** `portfull-<hash>.<region>-01.azurewebsites.net`.
   - It's Microsoft's default for new web apps created in the portal. The CLI needs `--domain-name-scope TenantReuse` to get it.
   - The alternative is the classic `portfull.azurewebsites.net`, if the name is free. It's easier to read, but after a deletion anyone could claim that name, and old README links would lead to their site.

## What the user sets up (Claude can't do these)

1. **An Azure account** at https://azure.microsoft.com/free (sign in with a Microsoft account):
   - **Free account:** a $200 credit for 30 days. It needs a phone number and a credit card for identity checks; the card isn't charged unless you upgrade.
     - Services stop when the credit runs out or the 30 days end, unless you upgrade to pay-as-you-go.
     - Upgrade before about 2027-01-05 to keep the demo up.
   - **Or Azure for Students,** if you're eligible: a $100 credit for 12 months and no card. It needs a full-time student at an accredited institution, verified with a school email.
2. **Multi-factor authentication** on that account, for example with Microsoft Authenticator. Azure requires it to sign in to the portal and the CLI.
3. **A budget alert** in Cost Management: for example $25 a month, emailing you at 80% and 100%.
4. **The Azure CLI:** install it with `winget install --exact --id Microsoft.AzureCLI`, then run `az login`. After that, Claude can run the `az` commands, and will ask before each step that creates a billable resource.
5. **A GitHub personal access token (classic)** with only `write:packages`, from https://github.com/settings/tokens/new?scopes=write:packages. GHCR accepts only classic tokens.
   - Log Docker in with `docker login ghcr.io -u its-bzak --password-stdin`.
   - Give the token a short expiry, and store it in a password manager.
6. **Secrets,** stored in a password manager. Claude never sees them.
   - **The SQL admin password and the `portfull_app` password:** letters and digits only, so they go into `DATABASE_URL` unchanged. Azure SQL needs at least three of uppercase, lowercase, digits and symbols, so mix upper- and lowercase letters with digits.
   - **A new `GITHUB_WEBHOOK_SECRET` for production,** not the local one.
   - **`SECRET_KEY`.**
   - Enter them in the portal (web app → Environment variables), not on a command line: PowerShell keeps a history of every command typed.
7. **A local `.env.azure`,** already gitignored by `.env.*`. It holds the admin `DATABASE_URL`, for commands run against Azure, such as `dotenv -f .env.azure run -- alembic upgrade head`. python-dotenv's `dotenv` command is already in `.venv`.

## Slices (one commit each, like the last two features)

1. **This plan.** Committed once the decisions are confirmed.
2. **Container image.** This needs no Azure account, so it can start right away.
   - **`Dockerfile`:**
     - The base image is `python:3.14-slim-trixie`, the same Python version as `.venv`.
     - It installs `msodbcsql18` and `libgssapi-krb5-2` following Microsoft's Debian steps: `packages-microsoft-prod.deb` for Debian 13, then `ACCEPT_EULA=Y`. Microsoft notes the driver needs `libgssapi-krb5-2` but doesn't declare it.
     - It copies only `app/` and `web/` (migrations run from your machine), and runs as a non-root user.
     - It ends with `CMD gunicorn --chdir app --bind 0.0.0.0:8000 --workers 1 --threads 16 --no-control-socket --access-logfile - app:app`, plus `EXPOSE 8000`.
     - It carries the label `org.opencontainers.image.source=https://github.com/its-bzak/portfull`, which links the package to the repository.
   - **`.dockerignore`:** `.env*`, `.venv/`, `app/venv/`, `.git/`, `app/tests/`, `__pycache__/`, `docs/`, and the Markdown files.
   - **`app/requirements.txt`:** add `gunicorn==27.0.1`. It installs on Windows but only runs on Linux, which is fine: locally the app runs with `flask run`.
   - **Tests in `app/tests/test_container.py`, with no Docker needed:**
     - `.dockerignore` excludes `.env` and the virtual environments.
     - The Dockerfile's command runs exactly one worker, which Flask-SocketIO requires.
   - **Check locally:**
     - `docker run --rm <image> python -c "import pyodbc; print(pyodbc.drivers())"` lists ODBC Driver 18.
     - Run the image on the Compose network against the local SQL Server. The page shows the seeded demo, and a signed delivery is stored.
     - Run it without `DATABASE_URL`: the page shows the sample data.
3. **Azure SQL.** Needs the account. Claude runs the `az` commands with the user's approval.
   - Create the resource group, then the logical server with SQL authentication and minimum TLS 1.2.
   - Create the database: Basic, with locally redundant backup storage.
   - Add a firewall rule for your IP.
   - Then `alembic upgrade head` and `flask seed-demo` through `.env.azure`.
   - Then create `portfull_app` with `db_datareader` and `db_datawriter`. This was done from this machine with the admin login, rather than in the portal's Query editor.
4. **App Service.**
   - Create the B1 Linux plan, then the web app from the GHCR image, using the hostname from decision 7.
   - Set these app settings:
     - `WEBSITES_PORT=8000`;
     - `DATABASE_URL` for `portfull_app`, with `Encrypt=yes` and no `TrustServerCertificate`;
     - `GITHUB_WEBHOOK_SECRET`;
     - `SECRET_KEY`.
   - Turn on Always On, WebSockets and HTTPS only, and set minimum TLS 1.2.
   - Turn off FTP and basic-auth publishing.
   - Send container logs to the filesystem, so `az webapp log tail` shows them.
   - Add SQL firewall rules for the web app's `possibleOutboundIpAddresses`, then remove the rule for your IP.
5. **Deploy and verify.**
   - Build the image, tag it with `git rev-parse --short HEAD`, push it to GHCR, and make the package public once.
   - Set the image on the web app, then check everything in "Done when".
6. **Docs.**
   - **`docs/deploy.md`:** first-time setup, redeploying, rolling back, adding your IP for maintenance, logs, and costs.
   - **The first ADR, `docs/decisions/0001-host-on-azure-app-service.md`:** the options compared and the decisions above.
   - **README:**
     - tick the two roadmap items;
     - add a "Hosting" design-decision row;
     - fill the configuration table's production column, or add a note on it;
     - add a demo link once it's live.
   - **CLAUDE.md:**
     - §1, the status;
     - §2, infrastructure;
     - §4, the new files;
     - §5, the Docker and deploy commands;
     - §11, the gotchas below that will last.
   - **`repository.md` and `session_memory.md`.**

## Done when

- [x] The image builds on this machine. On the Compose network, it serves the page with data from the local SQL Server and stores a signed delivery.
- [ ] `https://<app host>/` redirects to `/projects/acme-bakery`, which shows the seeded demo from Azure SQL, without the "Sample data" tag.
- [ ] A signed `ping` to `https://<app host>/webhooks/github` gets 200 `ignored`, and a wrong signature gets 401.
- [ ] The app connects as `portfull_app`, which can't change the schema: a `CREATE TABLE` as that user fails.
- [ ] Azure SQL accepts connections only from the web app's outbound IP addresses. The rule for your IP is removed after setup.
- [ ] Always On, WebSockets and HTTPS only are on. The container logs show requests and no secrets.
- [ ] A budget alert exists.
- [ ] `pytest` passes, both with and without the local database.
- [ ] The docs from slice 6 are written.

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
- **Cleanup:** the test rows were removed from the dev database afterwards.
- **Tests:** 268 pass with SQL Server. With `DATABASE_URL` blank, 214 pass and 54 are skipped.

## Out of scope

- **Socket.IO:** the next feature. This one only turns WebSockets on and runs a single worker.
- **GitHub Actions CI/CD:** a V1 roadmap item.
- **Also deferred:** a custom domain, Key Vault references, a managed identity for the database, staging slots (they need the Standard tier), autoscaling and Application Insights.
- **Registering webhooks on the demo repositories, and the backfill:** those come with the demo repositories feature.
- **Showing delivery outcomes in production logs.** They're logged at INFO, and nothing configures logging under gunicorn. GitHub's "Recent Deliveries" page shows each response, which is enough for the MVP.

## Slice 3 results (2026-12-06)

- **Created in Central US:**
  - the resource group `portfull-rg`;
  - the logical server `portfull-sql-m878gr`, with SQL authentication, minimum TLS 1.2 and public network access limited by the firewall;
  - the database `portfull`: Basic, 5 DTU, 2 GB, locally redundant backups, and the same collation as the local server (`SQL_Latin1_General_CP1_CI_AS`).
- **The firewall** has one rule, `dev-machine`, for the user's current IP. Replace it with the web app's outbound IPs in slice 4, then remove it.
- **`.env.azure`** was generated by a script that printed no secret. It holds:
  - `DATABASE_URL`: the admin, `portfull_admin`;
  - `APP_DATABASE_URL`: the app, `portfull_app`, which is the value for the web app's setting.

  The user copies both passwords into a password manager. No password appeared in the Azure CLI's files under `~/.azure`.
- **Migrated and seeded through `dotenv -f .env.azure run --`:**
  - `alembic upgrade head` ran `8b10832b8e63` on the empty database;
  - `alembic check` found no differences;
  - `seed-demo` added Acme Bakery.
- **`portfull_app`:**
  - reads the demo through `load_status_page()`;
  - can insert a delivery (the test was rolled back);
  - gets "permission denied" on `CREATE TABLE`.
- **The user's setup, checked:**
  - The free-trial subscription is enabled, with the spending limit on.
  - The $30 monthly budget sits at the billing account scope, not the subscription; this is a Microsoft Customer Agreement. It alerts at 80% of actual spend and 100% of forecast spend.
  - Docker is logged in to `ghcr.io`.
  - The GitHub token had `repo` as well as `write:packages`, and it was stored in `.env` as `GITHUB_TOKEN`. The user is replacing it with a `write:packages`-only token and clearing `GITHUB_TOKEN`.
  - The CLI token's `amr` claim shows only `pwd`, for a personal Microsoft account (`idp: live.com`). Microsoft account two-step verification may not show there, so the user should confirm it at account.microsoft.com/security.

## Gotchas

- **`.env` must never get into the image.** `.dockerignore` excludes it, and a test checks that. Under gunicorn nothing loads `.env`; only the `flask` command does. App Service passes the app settings to the container as environment variables.
- **The CPU architecture:** App Service runs amd64 images. This machine is amd64, so a plain `docker build` works. An ARM Mac would need `--platform linux/amd64`.
- **One gunicorn worker:** Flask-SocketIO can't share connections across workers. Its docs use `--threads 100` with `simple-websocket`; the Socket.IO feature revisits the thread count.
- **gunicorn 27's control socket:** by default it opens one in the user's home directory. The image's user has none, so gunicorn logged a permission error at start. The image runs with `--no-control-socket`.
- **The start probe:** App Service treats the container as started once `/robots933456.txt` answers. Flask's 404 counts.
- **Always On is required.** Without it, App Service unloads an idle app after about 20 minutes, and the first webhook after that could miss GitHub's 10-second limit.
- **Azure SQL closes idle connections.** `database.get_engine()` already uses `pool_pre_ping=True`, so stale ones are replaced.
- **The hosted `DATABASE_URL`:** `mssql+pyodbc://portfull_app:<password>@<server>.database.windows.net:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes`. A contained user only logs in when the URL names the database, which it does. Never log it.
- **Outbound IP addresses can change** if the plan moves to another tier or scale unit. Re-run the firewall step after any scaling.
- **Secrets on the command line stay in PowerShell's history** (PSReadLine). Use the portal, or `--password-stdin`.
- **GHCR:** check after the first push that the package is public. If it isn't, App Service can't pull the image without registry credentials.
- **The demo's lifetime:** a free-account subscription is disabled after 30 days unless it's upgraded to pay-as-you-go.
- **Free trials can't create Azure SQL in some regions,** including East US and East US 2 at the time. Check `Microsoft.Sql/locations/<region>/capabilities`: `reason` says "Provisioning is restricted".
- **`az` on Windows is a `.cmd` file.** An `&` in an `az rest --url` is read by cmd.exe, so pass query parameters with `--url-parameters`.
- **Budgets on a Microsoft Customer Agreement** can sit at the billing-account scope. `az consumption budget list` (subscription scope) doesn't show them.

## References

- [ODBC Driver for SQL Server on Linux (Debian steps)](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server?view=sql-server-ver17)
- [Configure a custom container for App Service](https://learn.microsoft.com/en-us/azure/app-service/configure-custom-container?tabs=debian): `WEBSITES_PORT`, app settings as environment variables, the start probe
- [Secure unique default hostnames](https://learn.microsoft.com/en-us/azure/app-service/reference-dangling-subdomain-prevention?tabs=cli)
- [Flask-SocketIO deployment](https://flask-socketio.readthedocs.io/en/latest/deployment.html)
- [Working with the GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Azure SQL Database single database pricing](https://azure.microsoft.com/en-us/pricing/details/azure-sql-database/single/)
- [Avoid charges with your Azure free account](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/avoid-charges-free-account)
- [Azure for Students](https://azure.microsoft.com/en-us/pricing/offers/students/)
- [Mandatory MFA for Azure](https://learn.microsoft.com/en-us/entra/identity/authentication/concept-mandatory-multifactor-authentication)
