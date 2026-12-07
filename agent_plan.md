# Agent Plan

The goal, scope and definition of done for the work in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Finishing the MVP: the next three tasks
**Branch:** each task gets its own branch from `main` (at `6838182`, after the Playground PR, #10). Task 1 was on `feature/client-updates`; task 2 is on `feature/backfill`.
**Status:** Task 1 is done: merged (PR #12, `9052902`) and deployed on 2026-12-06. Task 2, the backfill, is built and verified locally on `feature/backfill` (2026-12-06), not pushed yet. Its plan below was approved by the user on 2026-12-06. When a task starts, its detailed plan (slices, tests, gotchas) is written under it and approved by the user first.
**Last updated:** 2026-12-06

## Goal

Tick the MVP roadmap's last items by the MVP target, December 10, 2026:
- **Task 1:** "Add plain-English progress and manually maintained next steps".
- **Task 2:** "Backfill repository history through the GitHub REST API".
- **Task 3:**
  - "Configure demo using real repositories and register their webhooks";
  - "Deploy publicly accessible demo";
  - "Add README screenshot, demo link, and project motivation".

**Order: 1, 2, 3.** The backfill must also load what task 1 reads from GitHub, and the demo repositories need both.

**Time:** about 4½ days of work, with 4 days left. Task 1's "If time runs short" says what to defer first.

## Task 1: updates from the developer, written on GitHub

**Branch:** `feature/client-updates`. **Size:** about 1½ days.

**Why:** a client page whose latest note never changes undercuts the product.
- Today the note and "What's next" come only from the seed, so the page never says anything new from the developer.
- The checkboxes in "What's next" never tick: `NextStep` has no done state.

**Approach (chosen by the user on 2026-12-06):** the developer writes messages on GitHub, and the existing signed-webhook pipeline brings them to open pages live. No login is needed: GitHub's signature and the repository's permissions decide who can write.
- **A message** is a comment starting with `/update` on an issue labelled `client-updates`. The rest of the comment is its text.
- **The page** gets an "Updates from your developer" section **instead of the note callout and "What's next"**.
  - It lists the messages newest first: the latest 5, with "Show earlier updates" for the rest.
  - A new message arrives live, at the top.
- **Who can write:** only comments whose `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR`. Anyone can comment on a public repository.
- **Separate from activity:** messages are stored in `progress_notes`, never `activity_events`.

**User decisions (2026-12-06):**
- Progress (the milestones) stays as it is, seeded. **GitHub milestones and their dates are out of task 1** (see "After these").
- The author shown is the commenter's **GitHub username**: webhooks carry the login, not the person's name.
- **Edits and deletions follow GitHub, live.** An edit that removes the `/update` prefix also removes the message.

**Claude's calls, approved with the plan:**
- **The label is `client-updates`,** not `client-plan`: the issue no longer holds a plan.
- **Comments on pull requests are ignored.**
- **No Markdown:** a message is shown as plain text with its line breaks kept. Rendering Markdown would need `innerHTML`.
- **The updates issue stays out of Recent activity:** an `issues` event for an issue that already carries the label isn't added. Create the issue with its label from the start (`gh issue create --label client-updates`).
- **Playground:** its page hides the Updates section, as it hides Progress. Its seeded note's useful sentence ("Only the last 24 hours are shown") moves into the fixed "Try it live" text.
- **`next_steps`:** the table and `NextStep` model stay this time; only the API and the page stop using them. Dropping the table while the old revision still reads it would break the demo between the migration and the deploy. A later migration can drop it once the new code is live.

**Design:**
- **Data:** `progress_notes.github_comment_id` (`BIGINT`, nullable), with a **filtered unique index** `WHERE github_comment_id IS NOT NULL`.
  - A plain UNIQUE constraint won't do: SQL Server allows only one NULL in it, and seeded notes have none.
  - Nullable, so no server default is needed, and the old revision keeps working.
- **`github_events.py`** (stays pure): `_translate_issue_comment` returns a `DeveloperNote` (`comment_id`, `body`, `author`, `created_at`) to write, or a comment ID to remove.
  - `deleted` removes, with no label or author check; nothing happens if no message has that ID.
  - `created` and `edited` count only on a labelled issue that isn't a pull request, from an allowed author, with a body that starts with `/update` (any case, after leading whitespace) followed by whitespace or the end. The text is the rest, with `\r\n` turned into `\n` and the ends trimmed; an empty text doesn't count.
  - A comment that doesn't count: `created` is ignored, and `edited` removes the message, in case the prefix was taken out.
  - `author` is `comment.user.login`, and `created_at` is `comment.created_at`.
- **`deliveries.py`:** upserts the note by `github_comment_id` (a savepoint, with the expected unique-index violation falling back to an update, as for `source_key`), or deletes it within the repository's project. `DeliveryResult.notes_changed` says whether the page needs the notes again.
- **API and live updates:** `notes` (the newest 20, newest first, `{id, body, author, createdAt}`) replaces `latestNote`, and `nextSteps` goes. `load_live_update()` adds the whole `notes` list when they changed, so edits and deletions need no merging on the page.
- **The page:** `renderNotes()` replaces `renderLatestNote()` and `renderNextSteps()`. Notes after the 5th are hidden until "Show earlier updates" is pressed; the expanded state survives a live redraw. `demo-data.js` and the seed follow.
- **The webhook:** client repositories also send `issue_comment` events. The Playground keeps Issues only.

**Slices, one commit each, no push until asked:**
0. `docs: plan client updates` (this plan), and the `/init` edits to CLAUDE.md as their own commit.
1. `feat: store GitHub comment IDs on progress notes`: the model and the migration.
2. `feat: translate /update comments into developer messages`: `github_events.py`, the `issue_comment` payload fixtures and their tests.
3. `feat: store, edit and remove developer messages`: `deliveries.py`, and the delivery and webhook tests.
4. `feat: send developer messages in the API and live updates`: `status_page.py`, `live.py`, `demo-data.js`'s shape, and their tests.
5. `feat: show updates from the developer on the status page`: `web/` and the seed.
6. `docs: document client updates`: README, `docs/setup.md`, `docs/playground.md`, CLAUDE.md, `session_memory.md`.
7. **Deploy, after the user confirms:** the hosted migration first, then the image; the results recorded here.

**Known limits:**
- A late `created` delivery can overwrite a newer edit, like an out-of-order CI delivery.
- Comments posted before the issue got its label aren't loaded; the backfill (task 2) can fetch them.
- Taking the label off the issue leaves its messages up.

**Done when:**
- [x] Posting, editing and deleting an `/update` comment each show on an open page without a reload. Verified locally with signed deliveries in headless Chrome; a real comment on GitHub is checked in task 3.
- [x] The page lists the developer's updates, newest first, with "Show earlier updates" after the 5th.
- [x] A comment from someone without write access, or on an unlabelled issue, changes nothing.
- [x] Each `issue_comment` action is tested: a valid delivery, an ignored one, and a redelivery (CLAUDE.md §8).
- [x] The README item is ticked, and the docs are updated.
- [x] Deployed on 2026-12-06: Azure SQL migrated to `17d92bf0a6bf`, then the image `9052902` (revision `portfull--0000003`). The hosted pages were checked in headless Chrome.

## Task 2: the backfill

**Branch:** `feature/backfill`, from `main` at `5ff8163`. **Size:** about 1–2 days. **Status:** the plan below was approved on 2026-12-06; being built.

**Why:** webhooks only report new events, so a newly connected repository's page starts empty.

**User decisions (2026-12-06):**
- **Pushes are left out.** Since October 2025, the Events API keeps pushes for only 30 days (300 events at most), and its push payload no longer gives a commit count (`ref`, `head` and `before` only). Counting would cost one request per push, and could count a merge differently from the webhook. Pushes show from the moment a repository is connected.
- **How far back: the 50 newest items per repository,** `ACTIVITY_LIMIT` in `status_page.py`, which is what the page shows.

**Claude's calls, approved with the plan:**
- **The token is optional.** `GITHUB_TOKEN` (a fine-grained, read-only token for public repositories) is used when it's set. Without one, requests are unauthenticated: 60 an hour, and a backfill takes about 6.
- **The same titles and keys as webhooks:** each REST object is wrapped in a webhook-shaped payload and passed to `github_events.translate_event()`, so the wording, the keys and every rule have one source. A test checks this against the webhook fixtures.
- **`connect-repo --backfill`, with `--github-id` optional:** the ID is looked up on GitHub when it's left out, and checked against GitHub's when it's given. Without either, `connect-repo` never calls GitHub, as before.
- **GitHub first, then the database:** everything is fetched before the transaction, so a GitHub error changes nothing.
- **The repository is matched by GitHub ID,** not by name, so a renamed one still matches.
- **It doesn't publish to open pages.** It runs in its own process, like `remove-activity`; pages see it when they reload.

**Slices, one commit each:**
0. `docs: plan the backfill`: this section.
1. `refactor: share storing a translation between webhooks and the backfill`: `deliveries.apply_translation()`, with no change in behaviour.
2. `feat: read the GitHub REST API`: `app/github_api.py`, over `urllib`. It handles pagination, sends requests only to `https://api.github.com/`, explains errors (the rate limit, 401, 404), and never puts the token in a message.
3. `feat: translate repository history into activity and notes`: the pure part of `app/backfill.py`, recorded REST responses in `app/tests/payloads/rest_*.json`, and the tests.
4. `feat: backfill a connected repository`: fetching and storing, `flask backfill OWNER/NAME`, and `connect-repo --backfill`.
5. `docs: document the backfill`: README, `docs/setup.md`, `docs/deploy.md`, CLAUDE.md, `.env.example`, `session_memory.md` and this file.

No migration: the unique `(repository_id, source_key)` constraint already exists.

**Known limits:**
- Pushes from before the connection aren't loaded.
- A pull request opened as a draft gets its "Ready for review" time from when it was opened; the webhook uses when it became ready.
- An `/update` comment deleted on GitHub while the repository wasn't connected stays: the backfill writes notes and never removes them.
- Only an issue's latest close is loaded.
- In a repository with very frequent CI, check results can fill much of the 50, as they do live.

**Done when:**
- [x] Backfilling a repository fills its page. Running it again adds nothing, and a webhook for an event already backfilled adds nothing.
- [x] The tests use recorded REST responses in `app/tests/payloads/`, never the network (a request through the real opener fails the test).
- [x] `GITHUB_TOKEN` is never printed, and its setup is documented (`docs/setup.md`, step 7).
- [x] The README item is ticked.
- [x] Checked against real public repositories, locally: `its-bzak/portfull` (24 items) and `its-bzak/portfull-playground` (20), 5 requests each without a token.

## Task 3: real repositories behind Acme Bakery

**Branch:** `feature/demo-repositories`; mostly GitHub-side work, so the branch holds docs. **Size:** about half a day of setup, plus a few days of real activity.

**Approach (chosen by the user on 2026-12-06):** new public repositories for the fictional bakery, not existing projects.
- For example `its-bzak/acme-bakery-website` ("Website") and `its-bzak/acme-bakery-orders` ("Online ordering").
- Each has a small real codebase and a CI workflow, so checks show.
- Real activity in the days before the MVP target: commits, pull requests, issues, and a `client-updates` issue with `/update` comments (task 1).

**Steps:**
1. Create the repositories with `gh`, as for the Playground.
2. On Azure, `connect-repo` each to `acme-bakery`, then backfill it (task 2).
3. Register each webhook with the events tasks 1 and 2 need. Pipe the secret through stdin, as in `docs/playground.md`.
4. Replace Acme Bakery's seeded note with `/update` messages from GitHub, and set its milestones to match the bakery's stages.
5. README:
   - a screenshot of the Acme Bakery page;
   - the three items ticked;
   - a new demo note at the top, replacing "Its activity feed fills up once…".

**Done when:**
- [ ] Acme Bakery's page shows real activity, checks and developer updates from its repositories, live.
- [ ] Every webhook delivery gets 200, and no secret appears in outputs or logs.
- [ ] The three README items are ticked, with the screenshot.
- [ ] Costs are unchanged: GitHub and Actions are free for public repositories.

## After these

Candidates once the MVP is done, in the order recommended on 2026-12-06:
1. **GitHub Actions CI** running `pytest` on each PR, with SQL Server as a service container. It's a V1 item, and free on a public repository.
2. **Preview links:** a successful `deployment_status` becomes "A new version is ready to look at".
3. **Releases:** a published `release` becomes "Version 1.2 is live".
4. **Milestones from GitHub, then a drawn project timeline:** stages from the repository's GitHub milestones, with their due and closed dates (dropped from task 1 on 2026-12-06), then shown on a horizontal timeline with today's position.
5. **Smaller improvements:**
   - a curated feed: hide bots and chores, and group a day's pushes;
   - relative times that refresh on an open page.
6. **V1:** email digests, client replies and feedback, AI summaries, the reconciliation job. Replies need client sign-in.

## Ongoing

- **Interaction limits:** renew the Playground's before **2027-06-06 20:31 UTC** (`docs/playground.md`).
- **Azure trial:** upgrade it to pay-as-you-go around **2027-01-05**, or the demo goes offline.
