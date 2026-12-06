# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** The Playground: open an issue on GitHub, watch it appear live
**Branch:** `feature/playground`, created from `main` at `2f15ac5` (after the live feed PR, #9)
**Status:** Plan approved by the user on 2026-12-06. Slice 1 (this plan) is in progress.
**Last updated:** 2026-12-06

## Goal

A public repository, `its-bzak/portfull-playground`, where anyone with a GitHub account opens an issue and watches it appear on a Portfull status page, `/projects/playground`, within a second or two. It shows the real pipeline (GitHub webhook → Flask → SQL Server → Socket.IO → browser) with nothing staged. It's built for recruiters and interviewers.

The live feed built everything the Playground needs to receive and show events. This feature adds:
- the project and its repository;
- a "Try it live" link;
- a 24-hour window;
- ways to remove unwanted content;
- the GitHub side.

**Performance numbers.** The live feed measured latency with signed test deliveries. This feature measures it with real GitHub deliveries, so it includes GitHub's own delay.

## Already in place

- **Live updates:** a room per project slug, the `project-update` payload, reconnect with a resync, and the connection indicator (`app/live.py`, `web/live.js`).
- **Issues are translated:**
  - opened: "Added to the list: …";
  - closed: "Resolved: …".

  A close counts only with reason `completed`, or with no reason (`github_events._translate_issues`).
- **`flask seed-demo` and `flask connect-repo --project`** are the patterns for creating a project and connecting a repository.
- **The GitHub CLI** is installed and logged in as `its-bzak`, with the `repo` and `workflow` scopes. It isn't on the PATH of Claude's shells, so call it by its full path.

## Decisions (approved by the user on 2026-12-06)

1. **A bot closes each new issue** a few seconds after it's opened, with a thank-you comment linking to the page.
   - A visitor sees two live events, and the repository doesn't fill up with open issues.
   - The webhook sends **Issues events only**. The bot's workflow runs aren't shown as "checks", because they aren't tests.
2. **The README links both pages.** `/` stays on Acme Bakery, the client view.
3. **The GitHub side is scripted with `gh`:**
   - the repository and its settings;
   - the webhook. Its secret is piped from `.env.azure` through stdin, never put on disk or a command line, and never printed;
   - interaction limits.
4. **A project can be a playground:** a new column, `projects.is_playground`, from an Alembic migration.
   - It's a property of the project, so it holds locally, on Azure and in tests without configuration.
   - The column has a server default of false, so the code already running keeps working when the migration runs first.
5. **The `playground` project is seeded** by `flask seed-playground`, idempotent like `seed-demo`.
   - It has a note and three next steps that explain how to try it, written for recruiters, and no milestones.
   - The page hides the Progress block for a playground.
6. **The API, for a playground:**
   - activity from the last 24 hours only, still at most 50 items;
   - a `playground` object with `repositoryUrl` and `newIssueUrl`, which links to the repository's `say-hello.md` issue template.

   Every other project gets `playground: null`. This is the one deliberate exception to "no repository names leave the server".
7. **"Try it live"** is a callout in static markup on the page. Only the link's `href` comes from the API, and only an `https://github.com/` URL is used.
8. **A page left open keeps at most 50 activity items,** like the API returns, whatever the project.
9. **Moderation commands:** `flask list-activity` and `flask remove-activity`, in a new `app/moderation.py`.
   - `list-activity` replaces control characters in titles before printing, so a title can't send escape sequences to the terminal.
   - A removal reaches open pages only when they reload or reconnect. The command runs in another process, and there's no message queue.
10. **Interaction limits** are "existing users" for six months, the longest GitHub allows. They must be renewed by about 2027-06-06.

## Slices (one commit each)

1. **This plan.**
2. **Playground projects:** the model, the migration, `seed_playground_project()`, `flask seed-playground`, and tests.
3. **The API:** the 24-hour window and the `playground` field in `status_page.py`, and tests.
4. **The page:** "Try it live", the Progress block hidden for a playground, and trimming the feed to 50; checked in headless Chrome.
5. **Moderation:** `moderation.py`, `list-activity`, `remove-activity`, and tests.
6. **Deploy and measure:**
   - the Playground repository: its README, the issue template and the bot workflow;
   - the migration on Azure, the SHA-tagged image, the seed and `connect-repo`;
   - the webhook and the interaction limits;
   - verification, latency with real issues, and the results recorded here.
7. **Docs:** README, a new `docs/playground.md`, CLAUDE.md, `docs/setup.md`, `docs/deploy.md`, `repository.md` and `session_memory.md`.

## Done when

- [ ] An issue opened on `its-bzak/portfull-playground` appears on `/projects/playground` without a reload, and the bot's close appears as "Resolved".
- [ ] The Playground page shows "Try it live" with a link to the new-issue form, and hides the Progress block. Other projects show neither change.
- [ ] The Playground shows only the last 24 hours of activity; other projects show their whole history (up to 50 items).
- [ ] A page left open never shows more than 50 activity items.
- [ ] `list-activity` prints titles safely, and `remove-activity` removes the given items.
- [ ] The webhook sends only Issues events, interaction limits are on, and the webhook secret never appears in output or files.
- [ ] Latency from creating a real issue to it appearing on the page, p50 and p95, is recorded.
- [ ] `pytest` passes, with and without the local database.
- [ ] The docs from slice 7 are written.

## Out of scope

- **Visitors without a GitHub account** can't trigger an event. The page says a GitHub account is needed.
- **Removals reaching open pages live:** that needs a message queue or an authenticated admin endpoint.
- **Automatic content filtering.**
- **Pruning old Playground rows from the database:** they're small, and only 24 hours are shown.
- **The GitHub App connect flow:** a V1 possibility, not decided.
- **Real repositories behind Acme Bakery:** the next roadmap item.

## Gotchas

- **The bot must close with `--reason completed`.** Otherwise the close isn't shown.
- **No issue text may reach the bot's shell:** only the issue number, through `env:`. That prevents script injection from a title.
- **Downgrading the migration:** SQL Server won't drop a column that has a default constraint, so the downgrade uses `mssql_drop_default=True`.
- **The page URL is written in the bot's comment and the Playground README.** Update both if the Azure domain changes.
- **Issue titles are public, untrusted text.** The page writes them with `textContent`; the terminal gets them only through `list-activity`'s sanitizing.

## References

- [GitHub: interaction limits for a repository](https://docs.github.com/en/rest/interactions/repos)
- [GitHub: repository webhooks](https://docs.github.com/en/rest/repos/webhooks)
- [GitHub: issue templates](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository)
- [GitHub Actions: security hardening, script injection](https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions)
- [`gh issue close`](https://cli.github.com/manual/gh_issue_close)
