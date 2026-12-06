// Entry point for the status page. api.js loads the data and render.js turns
// it into DOM; this module decides what to show.
import { fetchProject } from "./api.js";
import { demoProject } from "./demo-data.js";
import { renderConnectionStatus, renderLoadError, renderProject } from "./render.js";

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
            // The connection tag stays empty: the data is loaded once, so
            // "Live" would be untrue. The Socket.IO feature will set it.
            renderProject(result.project);
            return;
        case "no-database":
            // The page runs without a database (no Docker, no accounts), so it
            // shows the sample project, labelled as sample data.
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

const slug = readSlug(location.pathname);
const result = slug === null ? { kind: "not-found" } : await fetchProject(slug);
try {
    show(result);
} catch (error) {
    // Data render.js can't draw (an invalid time, say) must not leave a
    // half-drawn page that looks real.
    console.error("Couldn't show the project:", error);
    renderLoadError(LOAD_ERRORS.error.title, LOAD_ERRORS.error.message);
}

// Later: a Socket.IO handler (in its own module) calls prependActivityItem()
// for each new event and renderConnectionStatus() as the connection changes.
