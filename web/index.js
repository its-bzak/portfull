// Entry point for the status page. api.js loads the data, live.js keeps it
// up to date, and render.js turns it into DOM; this module decides what to show.
import { fetchProject } from "./api.js";
import { demoProject } from "./demo-data.js";
import { subscribeToProject } from "./live.js";
import {
    prependActivityItem,
    renderConnectionStatus,
    renderHeader,
    renderLoadError,
    renderNotes,
    renderProject,
    trimActivity,
} from "./render.js";

// The API sends at most this many activity items (ACTIVITY_LIMIT in
// app/status_page.py); a page left open keeps to the same number.
const ACTIVITY_LIMIT = 50;

// Written for clients: no status codes, nothing technical.
const LOAD_ERRORS = {
    "not-found": { title: "Project not found", message: "Check the link you were sent." },
    error: { title: "We couldn't load this project", message: "Please try again in a minute." },
};

// The server serves this page at /projects/<slug> (and redirects / there).
function readSlug(pathname) {
    const match = /^\/projects\/([^/]+)$/.exec(pathname);
    if (!match) {
        return null;
    }
    try {
        return decodeURIComponent(match[1]);
    } catch {
        return null; // a malformed escape such as %E0
    }
}

function show(result) {
    switch (result.kind) {
        case "project":
            // The connection tag stays empty until live updates connect:
            // until then, "Live" would be untrue.
            renderProject(result.project);
            return;
        case "no-database":
            // The page runs without a database (no Docker, no accounts), so it
            // shows the sample project, labelled as sample data. Sample data
            // never gets live updates.
            renderProject(demoProject);
            renderConnectionStatus("demo");
            return;
        case "not-found":
            renderLoadError(LOAD_ERRORS["not-found"].title, LOAD_ERRORS["not-found"].message);
            return;
        default:
            renderLoadError(LOAD_ERRORS.error.title, LOAD_ERRORS.error.message);
    }
}

// Keeps an open page in step with the project. Each update adds the activity
// the page doesn't show yet, redraws the developer's notes when they changed,
// and redraws the header (checks, last updated); a reconnect reloads
// everything, because updates sent meanwhile were missed.
function startLiveUpdates(slug, project) {
    let current = project;
    let shownIds = new Set(project.activity.map((item) => item.id));

    function applyNotes(notes) {
        // The update holds every note, so an edited or removed one is right
        // too; only notes the page didn't have are highlighted.
        const shownNoteIds = new Set((current.notes ?? []).map((note) => note.id));
        const arrived = notes.filter((note) => !shownNoteIds.has(note.id));
        renderNotes(notes, { highlightIds: new Set(arrived.map((note) => note.id)) });
        return arrived;
    }

    function applyUpdate(update) {
        const arrivedNotes = update.notes ? applyNotes(update.notes) : [];

        const newItems = (update.activity ?? []).filter((item) => !shownIds.has(item.id));
        // Oldest first, so the newest ends up at the top of the feed.
        newItems.sort((a, b) => Date.parse(a.occurredAt) - Date.parse(b.occurredAt));
        for (const item of newItems) {
            prependActivityItem(item);
            shownIds.add(item.id);
        }
        if (newItems.length > 0) {
            trimActivity(ACTIVITY_LIMIT);
        }

        const newest = Math.max(
            Date.parse(current.updatedAt),
            ...newItems.map((item) => Date.parse(item.occurredAt)),
            ...arrivedNotes.map((note) => Date.parse(note.createdAt)),
        );
        current = {
            ...current,
            activity: [...newItems.reverse(), ...current.activity].slice(0, ACTIVITY_LIMIT),
            notes: update.notes ?? current.notes,
            repositories: update.repositories ?? current.repositories,
            updatedAt: new Date(newest).toISOString(),
        };
        renderHeader(current);
    }

    subscribeToProject(slug, {
        onUpdate(update) {
            try {
                applyUpdate(update);
            } catch (error) {
                // One bad update mustn't stop the ones after it.
                console.error("Couldn't show a live update:", error);
            }
        },
        onConnectionChange: renderConnectionStatus,
        async onReconnected() {
            const result = await fetchProject(slug);
            if (result.kind !== "project") {
                return; // keep what's shown; it's still the newest the page has
            }
            try {
                renderProject(result.project);
                current = result.project;
                shownIds = new Set(current.activity.map((item) => item.id));
            } catch (error) {
                console.error("Couldn't show the reloaded project:", error);
            }
        },
    });
}

const slug = readSlug(location.pathname);
const result = slug === null ? { kind: "not-found" } : await fetchProject(slug);
try {
    show(result);
    if (result.kind === "project") {
        startLiveUpdates(slug, result.project);
    }
} catch (error) {
    // Data render.js can't draw (an invalid time, say) must not leave a
    // half-drawn page that looks real.
    console.error("Couldn't show the project:", error);
    renderLoadError(LOAD_ERRORS.error.title, LOAD_ERRORS.error.message);
}
