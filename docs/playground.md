# The Playground

The Playground is a public status page that anyone with a GitHub account can add to. They open an issue on [`its-bzak/portfull-playground`](https://github.com/its-bzak/portfull-playground), and its title appears on [`/projects/playground`](https://portfull.purplerock-1631c0cd.centralus.azurecontainerapps.io/projects/playground) about two seconds later. A bot then closes the issue, and the page shows that too. Every item on the page comes from a real webhook, so a visitor sees the whole pipeline (GitHub → Flask → SQL Server → Socket.IO → browser) with nothing staged.

This page covers how the Playground is set up and how to run it: moderation, renewals and troubleshooting. Deploys and database access are in [deploy.md](deploy.md).

## The parts

| Part | Where | What it does |
|---|---|---|
| The project | `playground` in Azure SQL, `projects.is_playground = 1` | Created by `flask seed-playground`, with no milestones or notes: its "Try it live" text explains it. The hosted one was seeded earlier with a note and three next steps, which stay in the database but aren't shown |
| The repository | `its-bzak/portfull-playground` (GitHub ID 1486242118); local clone in `../portfull-playground` | Holds a README, the `say-hello.md` issue template and the bot. No code |
| The issue template | `.github/ISSUE_TEMPLATE/say-hello.md` | The title starts "Hello from ". `config.yml` turns blank issues off, so the web form always shows the template and its note that titles are public |
| The bot | `.github/workflows/close-issue.yml` | Closes each new issue as `completed`, with a thank-you comment, about 20 seconds after it's opened |
| The webhook | On the repository, ID 721577616 | Sends Issues events only, as JSON, to `/webhooks/github`, signed with the app's `GITHUB_WEBHOOK_SECRET`. Not Issue comments: a playground has no developer updates |
| Interaction limits | On the repository | "Existing users": accounts younger than 24 hours can't open issues. **They expire 2027-06-06 20:31 UTC** and must be renewed |

### How a playground page differs

The API and the page treat a project with `is_playground` differently from a client's project:

- **Only the last 24 hours of activity** (`PLAYGROUND_WINDOW` in `app/status_page.py`), still at most 50 items. Older rows stay in the database; they're small, and nothing prunes them.
  - The window applies when a page loads, not to live updates. An older item that arrives live, such as a delivery resent days later, shows on open pages until they reload.
- **A `playground` object in the API's answer,** with `repositoryUrl` and `newIssueUrl`. This is the one place a repository's name leaves the server: a client's page never shows which repositories are behind it. Every other project gets `playground: null`.
- **"Try it live":** a callout whose text is static markup. Only the link's `href` comes from the API, and the page uses it only if it's an `https://github.com/` URL.
- **No Progress block and no "Updates from your developer",** because a playground has no stages and no developer writing to a client.

## What a visitor sees

1. They open an issue. GitHub sends the webhook about 1.6 seconds later (the median). Portfull verifies it, stores it and pushes it to every open page; its own work takes about 35 ms.
2. "Added to the list: Hello from …" appears at the top of Recent activity.
3. About 20 seconds later the bot closes the issue, and "Resolved: Hello from …" appears.

Measured on 2026-12-06 with 10 issues opened through `gh issue create`, timed from the issue existing to its item in the page's DOM:

| | Median | 95th percentile |
|---|---|---|
| "Added to the list" | 1.64 s | 2.07 s |
| "Resolved" (the bot) | 18.6 s | 22.6 s |

The server's own time per delivery was 33 ms (median). Almost all of the rest is GitHub's delay before it sends the webhook.

## The bot

The workflow runs on `issues: opened`, waits 10 seconds so the visitor sees the first item arrive on its own, then runs `gh issue close --reason completed --comment "…"`.

- **It must close with the reason `completed`.** Portfull shows a close as "Resolved" only when its reason is `completed` (or missing). A close as "not planned" would show nothing.
- **No issue text reaches the shell.** Only the issue number and the repository's name are passed, through `env:`. A title like `$(curl …)` is never expanded into the script, so it can't run commands. Keep it that way: never put `${{ github.event.issue.title }}` or the body in a `run:` step.
- **Its permissions are `issues: write` only,** with no checkout. The token can't change the repository's contents.
- **Its close reaches Portfull.** A change made with the workflow's `GITHUB_TOKEN` doesn't trigger other workflows, but it does send webhooks.

## Moderation

Issue titles are public, untrusted text. To take one down:

1. **Allow your IP on Azure SQL for the session,** as in [deploy.md](deploy.md#run-migrations-and-cli-commands).
2. **Find the items.** `list-activity` shows the Playground's last 24 hours, newest first, with IDs:

   ```bash
   dotenv -f .env.azure run -- flask --app app/app.py list-activity            # --hours 48 to look further back
   ```

   Titles are printed with control and format characters escaped (`\x1b`, `\u202e`), so a title can't send escape sequences to your terminal.
3. **Remove both items for the issue,** "Added to the list" and "Resolved":

   ```bash
   dotenv -f .env.azure run -- flask --app app/app.py remove-activity 1234 1235
   ```

   It removes all the IDs or, if any is unknown, none. Pages already open keep showing the items until they reload or reconnect. The command runs in its own process, which can't reach the app's Socket.IO connections.
4. **Delete the issue** on GitHub. Each close is its own item, so if the issue were reopened and closed again, a new "Resolved" would appear:

   ```bash
   gh issue delete <number> --repo its-bzak/portfull-playground --yes
   ```

5. **If needed, block the user** from their GitHub profile ("Block or report"). The `gh` token's scopes don't include blocking.
6. **Remove the firewall rule.**

For a flood of issues, tighten the interaction limits to `contributors_only` (below) until it stops.

## Renew the interaction limits

GitHub allows at most six months. Renew before **2027-06-06 20:31 UTC**, then update this date here and in `session_memory.md`:

```bash
gh api --method PUT repos/its-bzak/portfull-playground/interaction-limits -f limit=existing_users -f expiry=six_months
gh api repos/its-bzak/portfull-playground/interaction-limits     # shows the limit and when it expires
```

While the limits have lapsed, anyone can open issues, including accounts created minutes ago.

## Check the webhook

Recent deliveries, with GitHub's response code:

```bash
gh api repos/its-bzak/portfull-playground/hooks/721577616/deliveries --jq '.[] | [.delivered_at, .event, .action, .status_code] | @tsv'
```

Every delivery should get 200:
- **Stored:** `opened` and `closed`.
- **Ignored:** everything else, such as `status_changed` (GitHub sends one alongside each open and close), `deleted`, `reopened` and `edited`.
- A 401 means the secret on the hook and the app's `GITHUB_WEBHOOK_SECRET` differ.
- A 5xx, or a timeout, means the app or the database was down.

GitHub doesn't redeliver failed deliveries on its own. To send one again:

```bash
gh api --method POST repos/its-bzak/portfull-playground/hooks/721577616/deliveries/<delivery id>/attempts
```

The app's side is in its log ([deploy.md](deploy.md#logs)): a line per delivery, such as `Webhook delivery <id> (issues 'opened'): stored in 33 ms`.

## Set it up from scratch

The Playground was set up on 2026-12-06 like this. Run the commands from the Portfull repository root, in Git Bash. If `gh` isn't on your PATH, call it by its full path, `"/c/Program Files/GitHub CLI/gh.exe"`.

1. **Create the repository** from the local clone, which holds the README, the template and the workflow:

   ```bash
   cd ../portfull-playground
   gh repo create its-bzak/portfull-playground --public --disable-wiki --source . --remote origin --push \
     --description "Open an issue and watch it appear on Portfull's live status page" \
     --homepage "https://<app host>/projects/playground"
   gh repo edit its-bzak/portfull-playground --enable-projects=false --enable-discussions=false
   cd ../portfull
   ```

   Pushing `.github/workflows/` needs a credential with the `workflow` scope.
2. **Run the migration, then seed and connect,** with a firewall rule, as in [deploy.md](deploy.md#run-migrations-and-cli-commands):

   ```bash
   dotenv -f .env.azure run -- alembic upgrade head
   dotenv -f .env.azure run -- flask --app app/app.py seed-playground
   dotenv -f .env.azure run -- flask --app app/app.py connect-repo its-bzak/portfull-playground \
     --github-id "$(gh api repos/its-bzak/portfull-playground --jq .id)" --display-name "Playground" --project playground
   ```

3. **Add the webhook.** The secret goes from `.env.azure` to GitHub through a pipe. It never goes on a command line, into a file or onto the screen:

   ```bash
   .venv/Scripts/python - <<'EOF' | gh api --method POST repos/its-bzak/portfull-playground/hooks --input - --jq '{id, events, active}'
   import json
   from dotenv import dotenv_values
   secret = dotenv_values(".env.azure")["APP_GITHUB_WEBHOOK_SECRET"]
   print(json.dumps({"name": "web", "active": True, "events": ["issues"], "config": {
       "url": "https://<app host>/webhooks/github", "content_type": "json", "insecure_ssl": "0", "secret": secret}}))
   EOF
   ```

   GitHub sends a `ping` at once; it should get 200. On macOS or Linux the interpreter is `.venv/bin/python`.
4. **Set the interaction limits,** as in [Renew the interaction limits](#renew-the-interaction-limits).
5. **Check it:** open the page, open an issue, and watch both items arrive. Then remove them, as in [Moderation](#moderation).

## If something changes

- **The app's domain** is written in several places: the bot's comment, the issue template, the Playground's README and its homepage, Portfull's README, and the webhook's URL. Update them all.
- **To update the webhook,** for a new domain or after changing the app's secret ([deploy.md](deploy.md#change-a-secret)):
  - Run step 3's command with `--method PATCH` to `repos/its-bzak/portfull-playground/hooks/721577616/config`, and a body of only `url`, `content_type`, `insecure_ssl` and `secret`.
  - Always send the secret, even if only the URL changed. Then it doesn't matter whether GitHub keeps a secret that a request leaves out.
  - Then ping the hook, and check that the ping gets 200 in the delivery list:

  ```bash
  gh api --method POST repos/its-bzak/portfull-playground/hooks/721577616/pings
  ```
- **A local Playground,** to try page changes without GitHub, is in [setup.md](setup.md#optional-a-local-playground).
