# 1. Host on Azure Container Apps, with Azure SQL Database

- **Status:** Accepted
- **Date:** 2026-12-06
- **Operations:** [docs/deploy.md](../deploy.md)

## Context

The MVP needs a public HTTPS demo. Whatever hosts it has to provide:

- **A container.** The app reaches SQL Server through pyodbc, which needs Microsoft's ODBC Driver 18. Managed Python runtimes don't include it, so the app ships as a Docker image with the driver installed.
- **One process that's always running.** GitHub waits about 10 seconds for a webhook response and doesn't redeliver failures on its own, so a cold start can lose an event. Flask-SocketIO, the next feature, also needs a single process: several would need a message queue to share connections.
- **WebSockets,** for Socket.IO.
- **SQL Server,** decided earlier (see the README): the demo uses the production database engine.
- **Low cost.** Portfull is a portfolio project that earns nothing; the target is about $10 a month.

The Azure account is a new free trial with a $200 credit. It has a spending limit, and it can't be upgraded to pay-as-you-go until its first billing cycle ends.

## Options considered

| Option | About per month | Outcome |
|---|---|---|
| App Service B1 Linux, running the image, plus Azure SQL Basic | $18 | **First choice, blocked.** The trial's App Service quota is 0 for every tier, F1 included. It can't request more (`MFARequired`, then no support plan), and it can't be upgraded yet. |
| **Container Apps (Consumption, one replica) plus Azure SQL Basic** | **$10** | **Chosen.** Container Apps has its own quota, which allows one environment in Central US, and runs the same image. |
| Render Starter plus Azure SQL Basic | $12 | Two providers. Azure SQL's firewall would have to admit Render's outbound addresses. |
| One VM (Hetzner CX23) running Docker Compose: the app, SQL Server Express and Caddy | €6 | Cheapest, but operating it means OS updates, backups and TLS. That's work the demo doesn't need to show. |
| Free tiers: App Service F1, Render free, the Azure SQL free offer | $0 | Cold starts. The free Azure SQL offer pauses after 15 minutes idle and takes about a minute to resume, and its first connection fails, so webhooks would be lost and a visitor's first load would fail. |

## Decision

Host the app on **Azure Container Apps** and the data on **Azure SQL Database, Basic tier (5 DTU, 2 GB)**, both in Central US. The trial refuses Azure SQL in East US and East US 2.

- **The image is public on GHCR,** tagged with the Git commit's short SHA. It holds no secrets, so Container Apps pulls it without credentials.
- **An environment with only the Consumption profile,** so there's no environment fee.
- **The app runs at 0.25 vCPU and 0.5 GiB, with min and max replicas both 1,** in single revision mode. That gives no cold starts and exactly one Socket.IO process. gunicorn runs one worker with threads.
- **Secrets are Container Apps secrets,** read as `DATABASE_URL`, `GITHUB_WEBHOOK_SECRET` and `SECRET_KEY`.
- **Two database logins.** The app's contained user can read and write but can't change the schema. Migrations run from the developer's machine with the admin login, before the deploy that needs them.
- **Azure SQL's firewall admits Azure services** (the `0.0.0.0` rule). Container Apps' outbound addresses can change, so a rule for this app's addresses alone wouldn't last.
- **Logs go to Log Analytics,** with 30-day retention and a 0.1 GB daily cap, which keeps them within the free allowance.

## Consequences

**What this gives:**
- The same image runs locally and in production, with HTTPS and WebSockets provided by the platform.
- A deploy is one command with an immutable tag, and rolling back is the same command with the previous tag.
- About $10 a month: roughly $4–5 for the app, mostly at the idle rate, plus $4.90 for the database. The trial credit covers the first month.
- Scaling to zero stays available if cost ever matters more than webhook latency.

**What it costs, and what was accepted:**
- **The database firewall is broad.** Any Azure resource, in any tenant, can reach Azure SQL's login endpoint. What protects the data is TLS, a 32-character random password, and an app login without schema rights. Closing that gap needs a private endpoint (about $8 a month) or a NAT gateway with a fixed address (about $35 a month). Either needs the environment in a virtual network, and an environment's network is fixed when the environment is created. So adding one means recreating the environment, which changes the app's default URL, unless a custom domain is in front of it. That's a V1 candidate.
- **No redundancy.** One replica means a platform restart or a deploy can drop requests for a few seconds, and a webhook GitHub sends then is lost. V1's reconciliation job recovers missed events.
- **Scaling out needs a message queue.** More than one replica would need Socket.IO's message queue, such as Redis, so the single replica is part of the design until then.
- **Secrets aren't in Key Vault,** and a changed secret takes effect only after the revision restarts. Key Vault references and a managed identity for the database are V1 candidates.
- **Costs follow traffic.** Busy all month, the app's CPU alone would cost about $11. A $30 budget alert watches the total.
- **The trial must be upgraded** to pay-as-you-go after its first billing cycle, or Azure disables the subscription and the demo goes offline.

App Service is still an option once the subscription is pay-as-you-go. Nothing in the image is specific to Container Apps, so moving would mean re-creating the hosting resources, not changing the app.
