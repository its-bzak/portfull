# Agent Plan

The goal, scope and definition of done for the feature in progress. This file is rewritten at the start of each feature; history lives in Git and `session_memory.md`.

**Feature:** Live activity feed with Socket.IO, built so the Playground can sit on top of it
**Branch:** `feature/live-feed`, created from `main` at `4352315` (after the hosting PR, #8)
**Status:** Plan approved by the user on 2026-12-06. Slice 1 (this plan) is in progress.
**Last updated:** 2026-12-06

## Goal

New GitHub activity appears on an open status page without a reload, usually within a second of GitHub's delivery. That ticks the MVP roadmap item "Implement live activity feed with Socket.IO", and it makes the footer's "This page updates automatically" true.

**What comes next.** The user chose the **Playground** for the MVP, on 2026-12-06: a public repository where a recruiter opens an issue and watches it appear on a status page. This feature builds the live pipeline so the Playground needs only configuration and a little UI. The GitHub App flow, in which a recruiter connects their own repository, stays a V1 possibility, not a decision.

**Performance numbers.** The user wants them for résumé bullets, so this feature measures webhook-to-browser latency on the live app.

## Already in place

- **`web/render.js`** has:
  - `prependActivityItem()`, with the `.is-new` highlight in `styles.css`, which respects reduced motion;
  - `renderConnectionStatus("live" | "reconnecting" | "offline")`;
  - `renderHeader()`.
- **`app/status_page.py`** has `serialize_activity()`, reserved for the live feed. Every item carries an `id`, so the page can skip one it already shows.
- **Production** runs gunicorn with one worker on exactly one Container Apps replica, which is what Flask-SocketIO needs.

## Findings (2026-12-06)

From the Flask-SocketIO and python-engineio docs and source:

- **gunicorn:** its threaded worker plus `simple-websocket` supports WebSockets. The documented command is `gunicorn -w 1 --threads 100`, and each open WebSocket holds a thread.
- **`flask run`** has no WebSocket support; the development server needs `socketio.run(app)`.
- **Origins:** by default only the same origin may connect. python-engineio also accepts the origin built from `X-Forwarded-Proto` and `X-Forwarded-Host`, so behind Container Apps' TLS proxy the check should pass without configuration. Slice 5 verifies that.
- **Connecting:** a `connect(auth)` handler receives the client's `auth` data and rejects a connection by raising `ConnectionRefusedError`.
- **Emitting from an HTTP route:** `socketio.emit(..., to=room)` works there; the context-aware `emit` doesn't.
- **Testing:** `socketio.test_client(app, auth=...)`, which reads received events with `.get_received()`.
- **The browser client:** JavaScript client 4.x matches python-socketio 5.x.
- **Versions:** Flask-SocketIO 5.7.2, simple-websocket 1.1.0 and socket.io-client 4.8.4 (MIT).

## Decisions (approved by the user on 2026-12-06)

1. **Rooms are per project:** `project:<slug>`.
   - The browser connects with `auth: {"project": <slug>}`. The server accepts a string of 1–100 characters (the width of `Project.slug`) and refuses anything else.
   - Connecting doesn't touch the database, so it stays fast and works without one.
   - Subscribing is public by slug, exactly like `GET /api/projects/<slug>`.
2. **One event, `project-update`:** `{"activity": [...], "repositories": [...]}`.
   - **Same shape as the API.** It's built by `status_page.load_live_update()` from the same serializers as the API (`serialize_activity()` and a new `serialize_repository()`), so the two can't drift.
   - **Activity is a list.** It usually holds 0 or 1 items; a list leaves room for the backfill.
   - **Repositories are included every time.** They carry check changes, such as a `workflow_run` that sets `pending`, which arrive without any activity.
3. **Publish after the commit, and never fail the delivery.**
   - `webhooks.py` calls `live.publish_delivery(session, result)` after `session.commit()`, so a viewer who reloads sees the same data as the update.
   - Only `stored` results publish; duplicates and ignored deliveries don't.
   - A failure while publishing is logged, never raised: the delivery is already stored, and the worst case is a viewer missing one update until they reload or reconnect.
4. **Threading mode, set explicitly.** pyodbc's calls block in C, so gevent couldn't make them cooperative.
5. **Production logs at INFO.** `app.logger` is set to INFO, so delivery outcomes, and a new processing time in milliseconds, reach Container Apps' logs. Until now nothing at INFO showed under gunicorn.
6. **Local development runs `python app/app.py`,** which loads `.env` by explicit path and calls `socketio.run(app, debug=True)`. `flask run` still works, but falls back to long-polling.
7. **The browser client is vendored** as `web/vendor/socket.io.esm.min.js`, like `icons.js`: no CDN and no build step.
   - The file is socket.io-client 4.8.4's ES module build, with its MIT banner.
   - Its tarball is checked against the npm registry's `dist.integrity` before the file is copied.
8. **`web/live.js` handles Socket.IO only and touches no DOM** (CLAUDE.md §6). `index.js` wires it to `render.js`.
   - **Sample data and error pages never subscribe.**
   - **Each update:**
     - prepends activity the page doesn't show yet;
     - replaces the repositories;
     - moves "Last updated" forward;
     - redraws the header.
   - **On a reconnect,** the page reloads the project from the API, so events missed while disconnected aren't lost.
   - **The indicator** shows "Live", "Reconnecting…", or "Offline" when the server refuses the connection.
9. **gunicorn runs `--threads 100`,** the documented value.
   - Each open WebSocket holds a thread, so about 95 viewers can be connected at once. That's plenty for the demo; more would need an async worker.
   - A deploy drops open connections. The page reconnects to the new revision and resyncs.
10. **Latency is measured on the live app** with a harness kept in the scratchpad. The numbers are recorded here and in `session_memory.md`. A committed benchmark can come with a later metrics step.

## Ready for the Playground

**What this feature gives it:**
- per-project rooms, so the Playground is just another project slug;
- an update that carries everything a page needs;
- reconnecting with a resync;
- the connection indicator;
- a latency harness to rerun.

**Left for the Playground feature:**
- the `its-bzak/portfull-playground` repository, its webhook and its project;
- a "Try it live" link to a prefilled new-issue form;
- showing only the last 24 hours of activity;
- trimming the live feed to 50 items on pages left open;
- GitHub's interaction limits;
- a command to remove an unwanted event.

## Slices (one commit each)

1. **This plan.**
2. **Server:**
   - `live.py`;
   - in `status_page.py`, `serialize_repository()` and `load_live_update()`;
   - in `deliveries.py`, `DeliveryResult.repository_id`;
   - in `webhooks.py`, publishing and timing;
   - in `app.py`, `init_app`, INFO logging and the `__main__` runner;
   - the requirements;
   - tests: a new `test_live.py`, plus additions to `test_deliveries.py` and `test_status_page.py`.
3. **Browser:**
   - the vendored client, `web/live.js`, and the `web/index.js` wiring;
   - a `test_routes.py` case for the vendored file's MIME type.
4. **gunicorn threads:** the `Dockerfile` change, and a `test_container.py` assertion.
5. **Deploy and measure:**
   - a SHA-tagged image, deployed with `az containerapp update`;
   - verification on Azure;
   - the latency numbers, recorded here.
6. **Docs:**
   - **README:** the roadmap tick, "How it works", the run command, and a design-decision row.
   - **CLAUDE.md:** §4, §5 and §11.
   - **`docs/setup.md`:** the start command, and live updates in step 6.
   - **`docs/deploy.md`:** connection capacity, and what a deploy does to open connections.
   - **`repository.md` and `session_memory.md`.**

## Done when

- [ ] A stored delivery reaches every open page of its project without a reload. Pages of other projects get nothing.
- [ ] Duplicate, ignored and unconnected deliveries send nothing.
- [ ] A check change with no activity updates the Parts row.
- [ ] The update's activity item equals the API's item for the same event.
- [ ] Stopping the server shows "Reconnecting…". After a restart the page shows "Live" again, with events sent while it was down.
- [ ] The page uses a WebSocket (not long-polling), through `python app/app.py` locally, gunicorn in Docker, and Container Apps' ingress.
- [ ] Sample-data and error pages don't connect.
- [ ] No console errors in Chrome at 1280 and 390 px, and no secrets in the logs.
- [ ] Webhook-to-browser latency on Azure, p50 and p95 over 30 deliveries, is recorded.
- [ ] `pytest` passes, both with and without the local database.
- [ ] The docs from slice 6 are written.

## Out of scope

- **The Playground itself** (see "Ready for the Playground").
- **More than one replica or worker:** that would need a Socket.IO message queue, such as Redis.
- **Authentication on subscriptions:** status pages are public by slug in the MVP.
- **Refreshing relative times on an open page,** such as "5 minutes ago" or the day headings. That's a known gap from the UI skeleton.
- **A committed benchmark** and production metrics dashboards.

## Gotchas

- **`flask run` falls back to long-polling;** WebSockets need `python app/app.py`, or gunicorn in the image.
- **Every open WebSocket holds a gunicorn thread,** so the thread count caps the number of viewers.
- **Use `socketio.emit` from routes,** not the context-aware `emit`, which needs a Socket.IO event context.
- **Publish only after the commit.** Publishing before would show viewers activity that a rollback could undo.
- **Use the repo's `.env` by path:** `load_dotenv()` with no path searches from the calling script's folder.

## References

- [Flask-SocketIO: getting started](https://flask-socketio.readthedocs.io/en/latest/getting_started.html)
- [Flask-SocketIO: deployment](https://flask-socketio.readthedocs.io/en/latest/deployment.html)
- [Flask-SocketIO: API reference](https://flask-socketio.readthedocs.io/en/latest/api.html), including the test client
- [python-socketio: version compatibility](https://python-socketio.readthedocs.io/en/latest/intro.html)
- [Socket.IO client API](https://socket.io/docs/v4/client-api/)
- [Container Apps ingress](https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview): WebSockets, the 240-second idle timeout
