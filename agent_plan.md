# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** GitHub webhook endpoint: signature verification, delivery deduplication and plain-English activity
**Branch:** `feature/webhook-endpoint` (created from `main` at `d7c5fd4`)
**Status:** Implemented (slices 2–6, one commit each) on the same branch, fast-forwarded to `main` after PR #5 merged slice 1. Every Done-when item is met. Not pushed; waiting for the user's review.
**Last updated:** 2026-12-06

## Goal

`POST /webhooks/github` accepts deliveries from GitHub and stores pushes, pull requests, issues and CI results from connected repositories as plain-English `activity_events` for the status page. It rejects any delivery whose `X-Hub-Signature-256` doesn't match, and ignores redeliveries.

This is the heart of the product (README, "How it works", steps 2 and 3), and the strictest project rules apply to it (CLAUDE.md §8 and §10). It's on the MVP's critical path (database → **webhooks** → Socket.IO → deployment), and the MVP is due December 10.

## Decisions (made by the user on 2026-12-06)

These are settled; implement them as written.

1. **A minimal `flask connect-repo` command is in scope.**
   - Why: webhooks from repositories that aren't in `repositories` are ignored, and nothing else adds rows there (the seed doesn't).
   - Usage: `flask --app app/app.py connect-repo OWNER/NAME --github-id 123 --display-name "Website" [--project acme-bakery]`.
   - `--project` defaults to `acme-bakery`.
   - It makes no GitHub API call. You find the ID yourself: it's the `id` field at `https://api.github.com/repos/OWNER/NAME`.
   - It fails with a clear message, and no traceback, when:
     - `OWNER/NAME` isn't in that form;
     - the project doesn't exist (the message suggests `flask seed-demo`);
     - the GitHub ID is already connected.
   - Like `seed-demo`, it turns `DatabaseConfigError` into a `click.ClickException`.
   - The backfill feature extends it later, to look up the ID itself and load history.
2. **CI comes from `workflow_run` (GitHub Actions), not `check_suite`.**
   - Why: `workflow_run`'s `requested` and `in_progress` actions can show "checks running". Repository webhooks only receive `check_suite`'s `completed` action, so `check_suite` could never show a pending state.
   - Only runs on the repository's default branch count, for both `checks_state` and activity, so pull request branches don't flood the client's feed.
3. **The import rule is narrowed to what actually matters.**
   - The new rule:
     - Importing the app must not load pyodbc.
     - The app must start, and serve the status page, without `DATABASE_URL`.
   - Module-level imports of `database`, `models` and SQLAlchemy in `app.py` and the blueprint are allowed. They don't load pyodbc; only `get_engine()` does, on its first call.
   - The blueprint is registered normally in `app/app.py`.
   - **CLAUDE.md §11 still states the old, stricter rule until slice 4 changes it.** So does `test_importing_the_app_loads_no_database_code` in [app/tests/test_seed.py](app/tests/test_seed.py). This decision overrides both. Slice 4 updates them together:
     - The test keeps the fresh-interpreter check, now with `DATABASE_URL` unset. It asserts that `pyodbc` isn't in `sys.modules` and that `/` still returns 200.
     - The CLAUDE.md §11 bullet changes to match.
4. **No real GitHub deliveries in this feature.**
   - Verify with signed requests instead: in tests, and against the local server (`flask run` plus a signed `curl` or a small Python script).
   - The tunnel choice, and registering webhooks on the demo repositories, belong to the demo-repositories task.
5. **"N changes saved" counts only new commits** (decided 2026-12-06, at the start of implementation).
   - Count the commits with `distinct: true`. When a branch is merged, its commits are listed again with `distinct: false`, and the client has already seen that work.
   - If the field is missing, count every commit.
   - A push with no new commits, such as a fast-forward of `main`, is ignored.

### Refinements made while planning the implementation (2026-12-06)

These fill gaps in the plan below. The user approved them with the implementation plan.

- **Translate before the database.** The route calls the pure `translate_event()` first, and `record_delivery()` receives the translation, not the payload. A malformed payload never reaches SQL Server.
- **Malformed payloads:** a signed payload that lacks a field its event always has raises `PayloadError`. The route answers 400 `{"error": "unexpected payload: …"}`, and nothing is stored.
- **Every verified delivery is recorded**, `ping` and unsupported actions included, so deduplication has one rule.
- **Issue closes count only when `state_reason` is missing, null or `completed`.** `not_planned`, `duplicate` and any later reason are ignored.
- **CI from forks:** a `workflow_run` whose `head_repository.id` isn't the repository's own is ignored. Otherwise a fork's pull request from its own `main` would pass the default-branch check.
- **`X-GitHub-Event`** must be 1–100 characters of `a-z`, `0-9` and `_` (the column is 100 wide, and the value is logged); otherwise 400.
- **Push `source_key`:** when `push:<ref>:<after>` would be over 200 characters, the ref is replaced by the first 16 hex characters of its SHA-256.
- **Lengths are UTF-16 code units,** as SQL Server counts `NVARCHAR(n)`: titles are cut without splitting an emoji.
- **Only expected `IntegrityError`s are caught:** those that name `pk_webhook_deliveries` or `uq_activity_events_repository_id_source_key`. Any other is raised.
- **Sessions:** `database.get_session()` returns a session with `expire_on_commit=False`, so the stored events stay readable after the commit. The route and the CLI commit with `session.commit()`, not `session.begin()`, so tests can hand them the rolled-back `session` fixture.
- **Known limitations:** with several workflows in one repository, the last result to arrive sets `checks_state`. A CI delivery that arrives out of order can set `pending` after a result.

## Request handling

Order matters: nothing is parsed or stored before the signature is verified (CLAUDE.md §10).

1. **Secret configured?** Read `GITHUB_WEBHOOK_SECRET`. If it's unset or blank, refuse every delivery with 500 and log an error. This fails closed: never accept an unsigned delivery.
2. **Verify the signature** over the raw body from `request.get_data()`:
   - The expected value is `"sha256=" + HMAC-SHA256(secret, body).hexdigest()`.
   - Compare it to the header with `hmac.compare_digest`, **as bytes**.
   - A missing or wrong signature → 401.
3. **Check the headers and body.**
   - `X-GitHub-Delivery` must be a UUID and `X-GitHub-Event` must be present; otherwise 400.
   - Parse the payload with `json.loads()` on the same verified bytes. It must be a JSON object; otherwise 400.
   - The webhook must be configured with content type `application/json`. Form-encoded deliveries → 415.
4. **Record the delivery** in `webhook_deliveries` and flush, in a new transaction. A primary-key violation means a redelivery: roll back and answer 200 `duplicate`.
5. **Find the repository:** match `payload["repository"]["id"]` against `repositories.github_id`. If it isn't connected, commit (the delivery stays recorded) and answer 200 `ignored`.
6. **Translate and store.**
   - Translate the event as in the table below.
   - Store the activity inside `session.begin_nested()`. A violation of the (`repository_id`, `source_key`) key means the backfill already stored it, so skip it without losing the delivery row.
   - For CI events, update `repositories.checks_state`.
7. **Commit** and answer 200 `stored`. The storage function returns the stored events, so the Socket.IO feature can broadcast them after the commit.

All of this is one transaction. If processing fails, nothing is stored, including the delivery, so a manual redelivery from GitHub still works.

### Responses

| Situation | Status | Body |
|---|---|---|
| Stored | 200 | `{"status": "stored", "activity": <count>}` |
| Redelivery (same delivery ID) | 200 | `{"status": "duplicate"}` |
| `ping`, an unsupported event or action, or an unconnected repository | 200 | `{"status": "ignored", "reason": "..."}` |
| Missing or invalid signature | 401 | `{"error": "invalid signature"}` |
| Bad `X-GitHub-Delivery` or `X-GitHub-Event`, or the body isn't a JSON object | 400 | `{"error": "..."}` |
| Not `application/json` | 415 | `{"error": "..."}` |
| Body over 25 MB (GitHub's own cap) | 413 | Flask's, from `MAX_CONTENT_LENGTH` |
| `GITHUB_WEBHOOK_SECRET` not set | 500 | Logged as an error |

Ignored events get a 2xx so GitHub's delivery log shows them as successful. The log also shows the JSON body, which helps with debugging.

## Event translation

These are pure functions: a payload in, activity out, with no Flask and no database, so pytest covers every wording (session decision, 2026-12-05). The titles follow [web/demo-data.js](web/demo-data.js), whose comments map each `kind` to its GitHub event.

| GitHub event and action | `kind` | Title | `occurred_at` | `source_key` |
|---|---|---|---|---|
| `push` with new commits (decision 5) | `work_saved` | `1 change saved` / `N changes saved` | See "Push time" | `push:<ref>:<after>` |
| `pull_request` `opened`, not a draft | `review_started` | `Ready for review: <PR title>` | `pull_request.created_at` | `pull_request:<number>:review_started` |
| `pull_request` `ready_for_review` | `review_started` | Same | `pull_request.updated_at` | Same as the row above, so it's stored once |
| `pull_request` `closed` with `merged: true` | `feature_finished` | `Finished and added: <PR title>` | `pull_request.merged_at` | `pull_request:<number>:merged` |
| `issues` `opened` | `item_added` | `Added to the list: <issue title>` | `issue.created_at` | `issue:<number>:opened` |
| `issues` `closed` | `item_resolved` | `Resolved: <issue title>` | `issue.closed_at` | `issue:<number>:closed:<closed_at>` |
| `workflow_run` `completed`, conclusion `success` | `checks_passed` | `Automated checks passed` | `workflow_run.updated_at` | `workflow_run:<id>:<run_attempt>` |
| `workflow_run` `completed`, conclusion `failure` or `timed_out` | `checks_failed` | `Automated checks spotted a problem; the team is on it` | Same | Same |

Notes:
- **CI state:**
  - `workflow_run` `requested` or `in_progress` → `checks_state = "pending"`, with no activity.
  - `completed` → `passing` or `failing`.
  - Other conclusions (cancelled, skipped, neutral, …) change nothing.
  - Only runs whose `workflow_run.head_branch` equals `repository.default_branch` count (decision 2).
- **Ignored:**
  - `ping`, which GitHub sends when a webhook is created.
  - Pull requests closed without merging.
  - Every action not in the table.
  - Pushes that delete a branch (`deleted: true`), pushes to tags (`refs/tags/…`), and pushes with no commits.
- **Push title:** drop the repository name the demo uses ("3 changes saved to the Website"). The feed already shows the repository next to each entry, and a name like "Online ordering" reads badly ("saved to the Online ordering").
- **Push time:**
  - Use `repository.pushed_at`. GitHub's docs don't state its type; it has historically been a Unix timestamp (seconds) in push payloads, unlike other events.
  - Accept either an integer or an ISO 8601 string. If it's missing or neither, use the time the delivery was received. Test all three cases.
  - Don't use commit timestamps: they carry the author's local offset and can be much older than the push.
- **Issues closed as not planned:** skip these when `issue.state_reason == "not_planned"`, and also for `duplicate` or any other reason except `completed` (see the refinements). If the field is missing, treat the close as resolved; the events page doesn't document `state_reason`. Test both cases.
- **The issue `source_key` includes `closed_at`,** so an issue that's closed, reopened and closed again records both closes.
- **Timestamps:** GitHub's ISO 8601 times (`"2026-12-05T14:30:00Z"`) parse with `datetime.fromisoformat()`, which accepts the `Z` from Python 3.11. `UtcDateTime` then stores them in UTC.
- **Titles are untrusted text:** store them as they are, cut to the column's 500 characters. The page writes them with `textContent` (CLAUDE.md §6).

## Suggested modules

- **`app/github_events.py`:** everything about GitHub's webhook format, with no Flask and no database. `verify_signature(secret, body, header) -> bool` and `translate_event(event, payload, received_at) -> Translation`. The translation is the activity to store and/or a `checks_state` change, or a reason to ignore the delivery.
- **`app/deliveries.py`:** `record_delivery(session, delivery_id, event, translation)`. It runs request-handling steps 4 to 6 in the caller's transaction and returns what it stored.
- **`app/webhooks.py`:** a Flask blueprint with a thin `POST /webhooks/github` route. It handles the secret, signature and headers, opens the session, and maps outcomes to the responses above. Register it in `app/app.py` and set `MAX_CONTENT_LENGTH` there.
- **`database.get_session()`** (optional): a helper the route uses, so tests can substitute their rolled-back session.

## Slices (one commit each)

1. **Plan:** this file. Done: committed on `feature/webhook-endpoint`.
2. **Signature and translation:** `app/github_events.py`, with unit tests. Add trimmed, real-shaped payloads as test fixtures in `app/tests/payloads/`.
3. **Storage:** `app/deliveries.py`, with database tests.
4. **Route:**
   - `app/webhooks.py`, registered in `app/app.py`, with route tests both with and without the database.
   - Also decision 3: rewrite the import-guard test and the CLAUDE.md §11 bullet.
5. **Connect a repository:** `flask connect-repo` (decision 1), with database tests. Like the seed tests, they use the rolled-back `session` fixture.
6. **Docs:**
   - README roadmap: tick "Build the webhook endpoint…" and "Write pytest tests for webhook handling".
   - `docs/setup.md`:
     - generating `GITHUB_WEBHOOK_SECRET`;
     - connecting a repository with `connect-repo`;
     - sending a signed test delivery to the local server.
   - CLAUDE.md §4 and §5, `repository.md`, `session_memory.md`.

## Out of scope

These are the next features, each in its own PR:
- **History backfill** through the GitHub REST API, and `connect-repo` looking up IDs itself.
- **Real deliveries:** choosing a tunnel and registering webhooks on the demo repositories.
- **Socket.IO:** broadcasting stored events. This feature only returns them from the storage function.
- **Status page API** replacing `web/demo-data.js`.
- **Hosted SQL Server and deployment.**
- **The V1 reconciliation job** for missed deliveries.

## Tests

These cover the CLAUDE.md §8 minimum, and more:
- **Signature (no database):**
  - GitHub's published example: secret `It's a Secret to Everybody`, body `Hello, World!` → `sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17`. This value was checked with Python on 2026-12-06.
  - A missing header, a `sha1=` prefix, a wrong secret, and a changed body.
  - A non-ASCII header returns `False`, not a `TypeError`.
- **Translation (no database):** every row of the table, every ignored case, and title truncation.
- **Route without a database:**
  - A missing signature → 401; an invalid one → 401.
  - The secret not set → 500.
  - A bad delivery ID → 400.
  - Prove the database is never touched: make `database.get_engine` raise.
- **Route with the database:**
  - A valid delivery of each supported event type stores the right row.
  - A duplicate delivery ID → 200 `duplicate`, with one row stored.
  - An unconnected repository → `ignored`, with the delivery still recorded.
  - An event already stored under the same `source_key` → the delivery is recorded, with no second event.
  - `checks_state` changes as expected.
- **Setup:**
  - Tests set `GITHUB_WEBHOOK_SECRET` to a test value with `monkeypatch`, never the value from `.env`, and sign bodies with a small helper.
  - Database tests use the `session` fixture, so nothing is committed.

## Done when

- [x] A correctly signed delivery of each supported event, from a connected repository, stores exactly one plain-English activity event.
- [x] A missing or wrong signature gets 401, and nothing is parsed or stored.
- [x] A redelivery gets 200 and stores nothing new.
- [x] Every test in "Tests" exists and passes, and `pytest` still passes without Docker. (2026-12-06: 221 passed with SQL Server; with `DATABASE_URL` blank, 180 passed and 41 skipped.)
- [x] The app still starts and serves the sample-data page with no database and no ODBC driver.
- [x] `flask connect-repo` connects a repository to a project, and refuses bad input with a clear message.
- [x] A signed request sent to the local server (`flask run`) is stored, and sending it again returns `duplicate`. (2026-12-06, on port 5055 with a throwaway secret; a wrong signature got 401. The test repository and its deliveries were then removed from the dev database.)
- [x] The docs from slice 6 are updated.

## Where to find things

**In this repository**
- [app/models.py](app/models.py):
  - `WebhookDelivery`: its primary key is the delivery ID (`UNIQUEIDENTIFIER`).
  - `ActivityEvent`: `kind`, `title`, `occurred_at` and `source_key`, unique per repository.
  - `Repository`: `github_id` and `checks_state`.
  - Also `ACTIVITY_KINDS`, `CHECKS_STATES` and `UtcDateTime`.
- [app/database.py](app/database.py): `get_engine()` and `DatabaseConfigError`.
- [app/app.py](app/app.py): where the blueprint is registered. The `seed-demo` command shows the pattern for `connect-repo`.
- [app/seed.py](app/seed.py): the demo project. `connect-repo` attaches to it by its slug, `acme-bakery`.
- [app/tests/conftest.py](app/tests/conftest.py): the `database_engine` and `session` fixtures. The `session` fixture rolls back after each test, and a commit inside it only releases a savepoint. The route commits, so in tests give it this session (by patching the session factory) instead of letting it open its own.
- [app/tests/test_seed.py](app/tests/test_seed.py): the import-guard test that decision 3 changes.
- [web/demo-data.js](web/demo-data.js) and [web/render.js](web/render.js): the wording, and the `kind` values the page renders.
- [.env.example](.env.example): `GITHUB_WEBHOOK_SECRET` is already listed here and in the README configuration table.
- CLAUDE.md:
  - §8: the required webhook tests.
  - §10: verify before acting; deduplicate by delivery ID.
  - §11: sign the raw body; GitHub's 10-second limit; tunnels.
- [README.md](README.md), "Why webhooks from day one?": the promises this feature has to keep.

**GitHub**
- [Webhook events and payloads](https://docs.github.com/en/webhooks/webhook-events-and-payloads): the delivery headers and every event's payload.
- [Validating webhook deliveries](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries): the signature scheme.
- [Best practices for using webhooks](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks).
- [Handling failed webhook deliveries](https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries).
- **Settings → Webhooks → Recent Deliveries** on any repository with a webhook:
  - It shows each payload GitHub sent and the response it got.
  - It can redeliver a delivery, which tests deduplication.
  - It's the easiest source of real payloads for test fixtures. Trim them, and remove anything personal.
  - Without a webhook set up yet, base the fixtures on the example payloads on GitHub's "Webhook events and payloads" page instead.

## Facts checked in GitHub's docs (2026-12-06)

- **Headers:** `X-GitHub-Event`; `X-GitHub-Delivery` (a GUID); `X-Hub-Signature-256` (sent only when a secret is set); `X-GitHub-Hook-ID`; and `User-Agent`, which starts with `GitHub-Hookshot/`.
- **Redeliveries** keep the same `X-GitHub-Delivery` ID, so delivery deduplication catches them. GitHub doesn't redeliver failed deliveries automatically.
- **Timeout:** GitHub records a delivery as failed after 10 seconds without a 2xx response. Keep the request free of outbound calls.
- **Size limits:** payloads are capped at 25 MB, and a push lists at most 2048 commits.
- **Merges:** `pull_request` has no `merged` action. A merge is `closed` with `merged: true`.
- **CI events:** repository webhooks receive `workflow_run` (`requested`, `in_progress`, `completed`), but only the `completed` action of `check_suite`.
- **New events:** GitHub recommends checking both the event (`X-GitHub-Event`) and the payload's `action`, because new ones get added.
- **Not stated in the docs:** the type of `repository.pushed_at` in push payloads, `issue.state_reason`, and the possible `workflow_run.conclusion` values. The translation notes say how to handle each one defensively. Treat any conclusion other than `success`, `failure` or `timed_out` as "change nothing".

## Gotchas

- **Compare signatures as bytes:** `hmac.compare_digest` raises `TypeError` on `str` values with non-ASCII characters (checked). With strings, a malicious header would turn a 401 into a 500.
- **Sign the raw bytes** from `request.get_data()`, never re-serialized JSON (CLAUDE.md §11). Parse JSON from those same bytes.
- **The delivery ID isn't signed.** A captured body replayed with a new ID passes delivery deduplication, but `source_key` stops it from adding a second event.
- **Don't log secrets or payloads:** never log the signature header, the secret, or whole payloads. Log the delivery ID, event, action and outcome.
- **The secret must match** in `.env` and in GitHub's webhook settings. Generate a long random one; the password generator in `docs/setup.md` works with more characters.
- **Restart Flask after changing `.env`:** it reads the file only at startup.
