# Deploying to Azure

The hosted demo runs the Docker image from this repository on **Azure Container Apps**, with its data in **Azure SQL Database**. This guide covers deploying a new version, maintenance and costs, then how everything was set up the first time. Why Container Apps and not App Service: [ADR 0001](decisions/0001-host-on-azure-container-apps.md).

**Demo:** https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io

Local development needs none of this; see [setup.md](setup.md). The Playground's repository, bot, webhook and moderation are in [playground.md](playground.md).

## What runs where

Everything is in the resource group `portfull-rg`, in Central US.

| Resource | Name | Size | About per month |
|---|---|---|---|
| Container Apps environment | `portfull-env` | Consumption profile only | free |
| Container app | `portfull` | 0.25 vCPU, 0.5 GiB, exactly one replica | $4–5 |
| Log Analytics workspace | `portfull-logs` | 30-day retention, 0.1 GB daily cap | free at this volume |
| Azure SQL logical server | `portfull-sql-…` | | free |
| Azure SQL database | `portfull` | Basic: 5 DTU, 2 GB | $4.90 |
| Container image | `ghcr.io/its-bzak/portfull` | public GitHub package | free |

The SQL server's name isn't written here, to avoid advertising the public endpoint. Look it up with `az sql server list -g portfull-rg --query "[].name" -o tsv`, or read the host in `.env.azure`; commands below show it as `<server>`.

How the app connects:
- **The app** logs in to the database as `portfull_app`, a contained user that can read and write rows but can't change the schema.
- **Migrations and CLI commands** (`seed-demo`, `seed-playground`, `connect-repo`, `backfill`, `list-activity`, `remove-activity`) run from your machine with the server's admin login.
- **Secrets** are Container Apps secrets, which the app reads as environment variables:

  | Secret | Environment variable |
  |---|---|
  | `database-url` | `DATABASE_URL` |
  | `github-webhook-secret` | `GITHUB_WEBHOOK_SECRET` |
  | `secret-key` | `SECRET_KEY` |

  The image holds no secrets.

### `.env.azure`

The production values live in `.env.azure` at the repository root. It's gitignored (`.env.*`), so it's never committed. Keep a copy in a password manager.

```
DATABASE_URL='mssql+pyodbc://portfull_admin:<admin password>@<server>.database.windows.net:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes'
APP_DATABASE_URL='mssql+pyodbc://portfull_app:<app password>@<server>.database.windows.net:1433/portfull?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes'
APP_GITHUB_WEBHOOK_SECRET='<64 hex characters>'
APP_SECRET_KEY='<64 hex characters>'
```

- **`DATABASE_URL`** is the admin login, for your machine. Commands run with `dotenv -f .env.azure run -- <command>` (python-dotenv's CLI, installed with the requirements), which then reach Azure SQL instead of the local database.
- **The `APP_` values** are what the container app's secrets hold.
- **The URL must name the database** (`/portfull`): a contained user can only log in to its own database.
- **Don't add `TrustServerCertificate`:** Azure SQL's certificate is verified.

## Deploy a new version

1. **Tag the image with its commit.** Deploy only committed code, and tag the image with the commit's short SHA (`git rev-parse --short HEAD`). Never use `latest`: the tag is what says what's running, and what rolling back goes back to.
2. **Run any new migration first,** as in [Run migrations and CLI commands](#run-migrations-and-cli-commands). The old revision keeps serving until the new one is ready, and rolling back reruns old code, so a migration must keep working with the code that's already deployed.
3. **Build and push the image.** Pushing needs `docker login ghcr.io` with a GitHub classic token that has only the `write:packages` scope.

   ```bash
   docker build -t ghcr.io/its-bzak/portfull:<sha> .
   docker push ghcr.io/its-bzak/portfull:<sha>
   ```

4. **Point the app at the new image.** This creates a new revision; once it's ready, it replaces the old one (single revision mode).

   ```bash
   az containerapp update -n portfull -g portfull-rg --image ghcr.io/its-bzak/portfull:<sha> --query properties.latestRevisionName -o tsv
   ```

5. **Check it.** Open the demo: once the page has connected for live updates, its header shows "Live". Then list the revisions:

   ```bash
   az containerapp revision list -n portfull -g portfull-rg --query "[].{name:name, active:properties.active, health:properties.healthState, image:properties.template.containers[0].image}" -o table
   ```

**Rolling back** is the same `az containerapp update` with the previous tag. The revision list shows which image each revision ran.

## Live connections

Each open status page keeps a Socket.IO connection to the app: a WebSocket, through Container Apps' ingress, which needs no configuration for it.

- **Capacity:**
  - gunicorn runs one worker with 100 threads, and each open page holds a thread. So about 95 pages can be open at once.
  - More would need an async worker, or several replicas with a Socket.IO message queue ([ADR 0001](decisions/0001-host-on-azure-container-apps.md)).
  - Don't raise `--workers` or the replica count on their own: Flask-SocketIO keeps its connections in one process.
- **What a deploy or restart does to open pages:**
  - Once the new revision is ready, the old replica is told to stop.
  - An open WebSocket never finishes on its own, so gunicorn waits out its `--graceful-timeout` of 10 seconds. That's shorter than Container Apps' 30-second grace period, so gunicorn exits on its own rather than being killed.
  - Until then, open pages stay connected to the old replica, which no longer receives webhooks.
  - Then they show "Reconnecting…", connect to the new revision, and reload the project. So an update sent during the switch shows up late, but it isn't lost.
- **Speed:** measured on 2026-12-06 over 30 test deliveries sent from a developer's machine:
  - the server handled a delivery in 34 ms (median; 95th percentile 49 ms);
  - the event appeared on an open page 89 ms after its webhook was sent (95th percentile 107 ms);
  - most of the difference is the network's round trip.

## Run migrations and CLI commands

Azure SQL's firewall admits only Azure services, so first allow your own IP address for the session. Then remove the rule.

```bash
az sql server firewall-rule create -g portfull-rg -s <server> -n dev-machine --start-ip-address <your IP> --end-ip-address <your IP>

dotenv -f .env.azure run -- alembic upgrade head
dotenv -f .env.azure run -- flask --app app/app.py connect-repo OWNER/NAME --display-name "Website" --backfill

az sql server firewall-rule delete -g portfull-rg -s <server> -n dev-machine
```

`GITHUB_TOKEN`, if you use one, can stay in `.env` alone: `flask` also loads `.env`, but never overrides a variable that's already set, so `.env.azure`'s `DATABASE_URL` still wins. The backfill reads GitHub before it writes anything, and it doesn't reach pages already open; they show the new items when they reload ([setup.md](setup.md), step 7).

To find your IP:
- The portal's SQL server **Networking** page offers "Add your client IPv4 address".
- A refused connection names the address it saw.

## Change a secret

Put the new value in a file and pass the file. Then the value isn't saved in your shell history, and on Windows the `&` in a database URL can't break `az`. `az` is a `.cmd` file there, so cmd.exe reads `&` as a command separator. `az` drops the file's trailing newline.

```bash
# secret.txt holds one line, for example:  github-webhook-secret=<new value>
az containerapp secret set -n portfull -g portfull-rg --secrets "@secret.txt" -o none
# Delete secret.txt, update .env.azure, then restart the revision: a changed secret isn't read until then.
az containerapp revision list -n portfull -g portfull-rg --query "[?properties.active].name" -o tsv
az containerapp revision restart -n portfull -g portfull-rg --revision <revision name>
```

Keep the quotes around `"@secret.txt"`: in PowerShell, a bare `@` starts splatting. A new webhook secret also has to be entered on each GitHub webhook.

## Logs

- **Live:**
  - The console log is gunicorn's start, the access log, and the app's own messages:
    ```bash
    az containerapp logs show -n portfull -g portfull-rg --follow
    ```
  - Platform events (image pulls, restarts, probe failures) come only as JSON:
    ```bash
    az containerapp logs show -n portfull -g portfull-rg --type system --format json
    ```
- **History:** the `portfull-logs` workspace keeps 30 days, in the tables `ContainerAppConsoleLogs_CL` and `ContainerAppSystemLogs_CL`. Query them from the workspace's **Logs** page in the portal. `az monitor log-analytics query` needs a CLI extension.
- **Webhook outcomes:**
  - Each verified delivery logs a line with its outcome (`stored`, `duplicate` or `ignored`, with the reason) and the server's time, such as `Webhook delivery <id> (issues 'opened'): stored in 34 ms`.
  - A bad signature or an unexpected payload logs a warning, and a database error logs a traceback.
  - GitHub's **Recent Deliveries** page, in each repository's webhook settings, also shows every response.
- **The daily cap:** at 0.1 GB a day, ingestion stops until the next day, rather than adding cost.

## Costs

The app runs one replica all month. Container Apps bills it by the second, with a cheaper idle rate whenever it's serving no requests and using almost no CPU. The monthly free grant (180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests per subscription) covers part of it, so a mostly idle month costs about $4–5. With $4.90 for the database, that's about **$10 a month** in total.

- **A budget alert,** $30 a month, is set on the billing account.
- **To spend less,** scale to zero: `az containerapp update -n portfull -g portfull-rg --min-replicas 0`. But the first request after an idle spell then waits for a cold start, which can be longer than GitHub's 10-second webhook timeout.
- **To stop everything,** delete the resource group: `az group delete -n portfull-rg`. That deletes the database too.
- **The subscription is an Azure free trial.** Upgrade it to pay-as-you-go once its first billing cycle ends, about 2027-01-05, or Azure disables it and the demo goes offline.

## First-time setup

These are the steps that created the resources above, in order. They need:
- an Azure subscription;
- the Azure CLI, signed in with `az login`;
- Docker;
- the GitHub token from step 3 of "Deploy a new version".

1. **Register the resource providers,** once per subscription:
   ```bash
   az provider register --namespace Microsoft.App --wait
   az provider register --namespace Microsoft.OperationalInsights --wait
   az provider register --namespace Microsoft.Sql --wait
   ```

2. **Push the image,** as in "Deploy a new version". Then make it public, so Container Apps can pull it without credentials: on GitHub, open the `portfull` package's settings and change its visibility.

3. **Create the resource group:**
   ```bash
   az group create -n portfull-rg -l centralus
   ```
   Some regions refuse Azure SQL on a free trial with "Provisioning is restricted in this region". Central US accepted it.

4. **Create Azure SQL.**
   - Generate two 32-character passwords of letters and digits, as in [setup.md, step 1](setup.md#1-configure-env), and write `.env.azure`.
   - Pick a globally unique server name.
   - Create the server and the database:
     ```bash
     az sql server create -n <server> -g portfull-rg -l centralus --admin-user portfull_admin --admin-password "@admin-password.txt" --minimal-tls-version 1.2
     az sql db create -s <server> -g portfull-rg -n portfull --service-objective Basic --backup-storage-redundancy Local
     ```
     `admin-password.txt` holds only the password; delete it afterwards.
   - Allow your IP, as in [Run migrations and CLI commands](#run-migrations-and-cli-commands).
   - Create the schema and the demo data:
     ```bash
     dotenv -f .env.azure run -- alembic upgrade head
     dotenv -f .env.azure run -- flask --app app/app.py seed-demo
     ```
   - Create the app's login. Run this T-SQL in the `portfull` database as the admin, with the portal's query editor or `sqlcmd`:
     ```sql
     CREATE USER portfull_app WITH PASSWORD = '<app password>';
     ALTER ROLE db_datareader ADD MEMBER portfull_app;
     ALTER ROLE db_datawriter ADD MEMBER portfull_app;
     ```
   - Admit Azure services. Container Apps' outbound addresses can change, so a rule for them wouldn't last:
     ```bash
     az sql server firewall-rule create -g portfull-rg -s <server> -n AllowAllWindowsAzureIps --start-ip-address 0.0.0.0 --end-ip-address 0.0.0.0
     ```

5. **Create the Log Analytics workspace,** with its retention and daily cap:
   ```bash
   az monitor log-analytics workspace create -g portfull-rg -n portfull-logs -l centralus --retention-time 30 --quota 0.1
   ```

6. **Create the environment.** It has workload profiles, but only the Consumption one, so it carries no management fee. The workspace key goes through a variable, so it isn't printed. In PowerShell:
   ```powershell
   $workspaceId = az monitor log-analytics workspace show -g portfull-rg -n portfull-logs --query customerId -o tsv
   $workspaceKey = az monitor log-analytics workspace get-shared-keys -g portfull-rg -n portfull-logs --query primarySharedKey -o tsv
   az containerapp env create -n portfull-env -g portfull-rg -l centralus --enable-workload-profiles true --logs-destination log-analytics --logs-workspace-id $workspaceId --logs-workspace-key $workspaceKey --query properties.provisioningState -o tsv
   ```
   In bash, set the variables with `workspaceId=$(az …)` instead.

7. **Create the app** from a YAML file. It holds the secrets, so write it outside the repository and delete it as soon as `az` has read it. Get the environment ID with `az containerapp env show -n portfull-env -g portfull-rg --query id -o tsv`.

   ```yaml
   location: centralus
   properties:
     managedEnvironmentId: <environment ID>
     workloadProfileName: Consumption
     configuration:
       activeRevisionsMode: Single
       ingress:
         external: true
         targetPort: 8000
         transport: auto
         allowInsecure: false
       secrets:
         - name: database-url
           value: '<APP_DATABASE_URL>'
         - name: github-webhook-secret
           value: '<APP_GITHUB_WEBHOOK_SECRET>'
         - name: secret-key
           value: '<APP_SECRET_KEY>'
     template:
       containers:
         - name: portfull
           image: ghcr.io/its-bzak/portfull:<sha>
           resources:
             cpu: 0.25
             memory: 0.5Gi
           env:
             - name: DATABASE_URL
               secretRef: database-url
             - name: GITHUB_WEBHOOK_SECRET
               secretRef: github-webhook-secret
             - name: SECRET_KEY
               secretRef: secret-key
       scale:
         minReplicas: 1
         maxReplicas: 1
   ```

   ```bash
   az containerapp create -n portfull -g portfull-rg --yaml <path to app.yaml> --query properties.configuration.ingress.fqdn -o tsv
   ```

   Why these settings:
   - **One replica, no more:** Flask-SocketIO needs a single process.
   - **One replica, never zero:** webhooks get an answer without a cold start.
   - **Port 8000** is where gunicorn listens in the image.

8. **Check it:**
   - `/` redirects to `/projects/acme-bakery`, which shows the seeded demo without the "Sample data" tag.
   - A signed test delivery, like the ones in [setup.md, step 6](setup.md#6-receive-webhooks-locally) but sent to `https://<app host>/webhooks/github` and signed with `APP_GITHUB_WEBHOOK_SECRET`, gets 200. A `ping` is recorded and ignored. A wrong signature gets 401.
   - Then remove your firewall rule.

## Troubleshooting

- **The page says "We couldn't load this project".** The app can't reach the database. Check that the `AllowAllWindowsAzureIps` rule exists, and that the `database-url` secret is the app's URL from `.env.azure`. Then read the console log.
- **Webhooks get 401.** The secret on GitHub doesn't match `github-webhook-secret`, or the secret was changed without restarting the revision.
- **Webhooks get 500 "webhooks are not configured on this server".** The `GITHUB_WEBHOOK_SECRET` environment variable or its secret is missing.
- **Webhooks get 500 "database error".** The app couldn't store the delivery; the console log has the traceback. GitHub doesn't redeliver on its own, but its Recent Deliveries page can redeliver by hand.
- **`az` fails with "'Encrypt' is not recognized" or a similar cmd.exe error.** An `&` reached cmd.exe through `az.cmd`. Pass the value in a file (`"@file"`), as in [Change a secret](#change-a-secret).
- **A revision isn't healthy.** The system log (`--type system --format json`) shows image pull errors and probe failures. A private image gets an authentication error: make it public, as in first-time setup step 2.
