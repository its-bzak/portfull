// DOM rendering for the status page. Functions here only turn data into DOM;
// loading data and Socket.IO event handling live elsewhere.
//
// Text from GitHub (pull request titles, commit messages, issue titles) is
// untrusted, so every value is written with textContent, never innerHTML.
import { buildIcon } from "./icons.js";

// Every status pairs colour with text, so meaning never relies on colour alone.
const PROJECT_STATUSES = {
    on_track: { text: "On track", tone: "success" },
    needs_attention: { text: "Needs attention", tone: "attention" },
    paused: { text: "Paused", tone: "neutral" },
};

const CHECK_STATES = {
    passing: { icon: "check", text: "automated checks passing", tone: "success" },
    failing: { icon: "x", text: "automated checks failing", tone: "danger" },
    pending: { icon: "dot-fill", text: "automated checks running", tone: "attention" },
};

// Read by screen readers after each stage; "in progress" is also shown as a tag.
const MILESTONE_STATE_TEXT = {
    done: "done",
    in_progress: "in progress",
    upcoming: "not started",
};

// badge: neutral (grey circle), done (purple: finished or resolved),
// danger (red: a problem), success (grey circle with a green icon).
const ACTIVITY_KINDS = {
    work_saved: { icon: "git-commit", badge: "neutral" },
    review_started: { icon: "git-pull-request", badge: "neutral" },
    feature_finished: { icon: "git-merge", badge: "done" },
    item_added: { icon: "issue-opened", badge: "neutral" },
    item_resolved: { icon: "issue-closed", badge: "done" },
    checks_passed: { icon: "check", badge: "success" },
    checks_failed: { icon: "x", badge: "danger" },
};
// New event kinds can reach the page before this file knows about them.
const UNKNOWN_ACTIVITY_KIND = { icon: "dot-fill", badge: "neutral" };

// The developer's newest messages shown at first; "Show earlier updates" reveals the rest.
const VISIBLE_NOTES = 5;

const CONNECTION_STATES = {
    demo: { text: "Sample data", tone: "neutral" },
    live: { text: "Live", tone: "success" },
    reconnecting: { text: "Reconnecting…", tone: "attention" },
    offline: { text: "Offline", tone: "danger" },
};

// Relative phrases ("5 minutes ago") are embedded in English sentences, so they
// use English. Dates and times follow the viewer's locale (12 h vs 24 h, etc.).
const relativeTimeFormat = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const shortDateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const timeOfDayFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const dayHeadingFormat = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "short", day: "numeric" });
const fullDateTimeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "full", timeStyle: "short" });

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

// ---------------------------------------------------------------- public API

export function renderProject(project) {
    renderHeader(project);
    renderPlayground(project.playground ?? null);
    // A playground has no stages or developer; "No stages shared yet" and an
    // empty updates list would look broken. Its "Try it live" text says enough.
    getElement("progress-block").hidden = Boolean(project.playground);
    getElement("updates").hidden = Boolean(project.playground);
    renderMilestones(project.milestones ?? []);
    renderNotes(project.notes ?? []);
    renderActivity(project.activity ?? []);
    // Shown only once everything is drawn: a render that throws partway
    // leaves them hidden, and renderLoadError() takes over.
    getElement("project-properties").hidden = false;
    getElement("bottom-container").hidden = false;
}

export function renderHeader(project) {
    document.title = `${project.name} · Portfull`;
    getElement("breadcrumb-project").textContent = project.name;
    getElement("project-name").textContent = project.name;
    getElement("project-summary").textContent = project.summary ?? "";
    renderPropertyIcons();
    renderProjectStatus(project.status);
    setTime(getElement("project-updated"), project.updatedAt, formatRelativeTime);
    renderWorkstreams(project.repositories ?? []);
}

export function renderMilestones(milestones) {
    const doneCount = milestones.filter((milestone) => milestone.state === "done").length;
    const percentDone = milestones.length ? Math.round((doneCount / milestones.length) * 100) : 0;

    getElement("milestone-summary").textContent = milestones.length
        ? `${doneCount} of ${milestones.length} complete`
        : "No stages shared yet";
    getElement("progress-fill").style.width = `${percentDone}%`;

    getElement("milestones").replaceChildren(
        ...milestones.map((milestone) => {
            const item = buildElement("li", { className: "checklist-item" });
            item.dataset.state = milestone.state;
            item.append(
                buildCheckbox(milestone.state === "done"),
                buildElement("span", { className: "checklist-text", text: milestone.title }),
            );
            if (milestone.state === "in_progress") {
                item.setAttribute("aria-current", "step");
                item.append(buildTag("In progress", "accent"));
            } else {
                const stateText = MILESTONE_STATE_TEXT[milestone.state] ?? MILESTONE_STATE_TEXT.upcoming;
                item.append(buildVisuallyHidden(` (${stateText})`));
            }
            return item;
        }),
    );
}

// The developer's messages, newest first, as the API sends them. Draws the
// whole list each time: a live update brings every note, so an edited or
// removed one needs no merging. highlightIds marks notes that just arrived.
export function renderNotes(notes, { highlightIds = new Set() } = {}) {
    getElement("updates-list").replaceChildren(
        ...notes.map((note) => {
            const item = buildNoteItem(note);
            if (highlightIds.has(note.id)) {
                item.classList.add("is-new");
            }
            return item;
        }),
    );
    getElement("updates-empty").hidden = notes.length > 0;
    showEarlierNotes();
}

export function renderActivity(items) {
    const feed = getElement("activity-feed");
    feed.replaceChildren();
    const newestFirst = [...items].sort(
        (a, b) => parseTimestamp(b.occurredAt) - parseTimestamp(a.occurredAt),
    );
    for (const item of newestFirst) {
        getDayList(feed, parseTimestamp(item.occurredAt), { atStart: false }).append(buildActivityItem(item));
    }
    updateActivityEmptyState(feed);
}

// For live updates: adds one new event to the top of the feed and highlights it.
export function prependActivityItem(item) {
    const feed = getElement("activity-feed");
    const element = buildActivityItem(item);
    element.classList.add("is-new");
    getDayList(feed, parseTimestamp(item.occurredAt), { atStart: true }).prepend(element);
    updateActivityEmptyState(feed);
}

// For a page left open: keeps the first `limit` items, as listed, and drops
// day groups left empty, so the feed stays as long as a fresh load's.
export function trimActivity(limit) {
    const feed = getElement("activity-feed");
    for (const item of [...feed.querySelectorAll(".activity-item")].slice(limit)) {
        item.remove();
    }
    for (const day of feed.querySelectorAll(".activity-day")) {
        if (!day.querySelector(".activity-item")) {
            day.remove();
        }
    }
    updateActivityEmptyState(feed);
}

// A playground's "Try it live" callout (docs/playground.md). Its text is fixed
// in index.html; only the link comes from the API, and only one to GitHub.
export function renderPlayground(playground) {
    const callout = getElement("try-it");
    const url = playground?.newIssueUrl;
    callout.hidden = !isGitHubUrl(url);
    if (callout.hidden) {
        return;
    }
    getElement("try-it-link").href = url;
    getElement("try-it-icon").replaceChildren(buildIcon("issue-opened"));
}

// For a page with no project to show: says why in the header and hides the
// rest, including anything a render that failed partway left behind.
export function renderLoadError(title, message) {
    document.title = `${title} · Portfull`;
    getElement("breadcrumb-project").textContent = "";
    getElement("project-name").textContent = title;
    getElement("project-summary").textContent = message;
    getElement("project-properties").hidden = true;
    getElement("bottom-container").hidden = true;
}

export function renderConnectionStatus(state) {
    const connection = CONNECTION_STATES[state];
    if (!connection) {
        throw new Error(`Unknown connection state: ${state}`);
    }
    const indicator = getElement("connection-status");
    indicator.dataset.tone = connection.tone;
    const dot = buildElement("span", { className: "status-dot" });
    dot.setAttribute("aria-hidden", "true");
    indicator.replaceChildren(dot, document.createTextNode(connection.text));
}

// ----------------------------------------------------------- header pieces

// The property labels name their icon in data-icon; the path data lives in icons.js.
function renderPropertyIcons() {
    for (const placeholder of document.querySelectorAll(".property-icon[data-icon]")) {
        placeholder.replaceChildren(buildIcon(placeholder.dataset.icon));
    }
}

function renderProjectStatus(status) {
    const tag = getElement("project-status");
    const projectStatus = PROJECT_STATUSES[status];
    tag.hidden = !projectStatus;
    if (!projectStatus) {
        return;
    }
    tag.dataset.tone = projectStatus.tone;
    tag.textContent = projectStatus.text;
}

function renderWorkstreams(repositories) {
    const list = getElement("workstreams");
    // A project with no repositories connected yet has no parts to list.
    list.closest(".property").hidden = repositories.length === 0;
    list.replaceChildren(
        ...repositories.map((repository) => {
            const item = buildElement("li", { className: "workstream" });
            const checks = CHECK_STATES[repository.checks];
            if (checks) {
                item.dataset.tone = checks.tone;
                item.title = `${repository.displayName}: ${checks.text}`;
                item.append(buildIcon(checks.icon));
            }
            item.append(buildElement("span", { text: repository.displayName }));
            if (checks) {
                item.append(buildVisuallyHidden(`, ${checks.text}`));
            }
            return item;
        }),
    );
}

// ------------------------------------------------------------ note pieces

function buildNoteItem(note) {
    const item = buildElement("li", { className: "callout update" });

    const avatar = buildElement("span", { className: "avatar", text: note.author.trim().charAt(0).toUpperCase() });
    avatar.setAttribute("aria-hidden", "true");

    const meta = buildElement("p", { className: "callout-meta" });
    meta.append(
        buildElement("span", { text: note.author }),
        " · ",
        buildTime(note.createdAt, (date) => shortDateFormat.format(date)),
    );

    const content = buildElement("div", { className: "callout-content" });
    // Plain text from a GitHub comment; CSS keeps its line breaks.
    content.append(buildElement("p", { className: "update-body", text: note.body }), meta);

    item.append(avatar, content);
    return item;
}

// Shows the newest notes, and the rest once the button is pressed. Whether
// they're shown is kept on the list, so a live redraw doesn't fold them away.
function showEarlierNotes() {
    const list = getElement("updates-list");
    const button = getElement("updates-more");
    const items = [...list.children];
    const earlierCount = Math.max(0, items.length - VISIBLE_NOTES);
    const expanded = earlierCount > 0 && list.dataset.expanded === "true";

    items.forEach((item, index) => {
        item.hidden = index >= VISIBLE_NOTES && !expanded;
    });
    button.hidden = earlierCount === 0;
    button.setAttribute("aria-expanded", String(expanded));
    button.textContent = expanded
        ? "Show fewer updates"
        : `Show ${earlierCount} earlier ${earlierCount === 1 ? "update" : "updates"}`;
    // A property, not addEventListener, so redrawing never adds a second handler.
    button.onclick = () => {
        list.dataset.expanded = String(!expanded);
        showEarlierNotes();
    };
}

// ---------------------------------------------------------- activity pieces

function buildActivityItem(item) {
    const kind = ACTIVITY_KINDS[item.kind] ?? UNKNOWN_ACTIVITY_KIND;
    const element = buildElement("li", { className: "activity-item" });

    const badge = buildElement("span", { className: "timeline-badge" });
    badge.dataset.badge = kind.badge;
    badge.append(buildIcon(kind.icon));

    const meta = buildElement("p", { className: "activity-meta" });
    if (item.repository) {
        meta.append(`${item.repository} · `);
    }
    meta.append(buildTime(item.occurredAt, (date) => timeOfDayFormat.format(date)));

    const body = buildElement("div", { className: "activity-body" });
    body.append(buildElement("p", { className: "activity-title", text: item.title }), meta);

    element.append(badge, body);
    return element;
}

// Returns the <ol> for the given day, creating its group (with a heading) if needed.
function getDayList(feed, date, { atStart }) {
    const key = toDayKey(date);
    const existing = feed.querySelector(`.activity-day[data-day="${key}"] .activity-list`);
    if (existing) {
        return existing;
    }
    const group = buildElement("section", { className: "activity-day" });
    group.dataset.day = key;
    const list = buildElement("ol", { className: "activity-list" });
    group.append(buildElement("h3", { text: formatDayHeading(date) }), list);
    if (atStart) {
        feed.prepend(group);
    } else {
        feed.append(group);
    }
    return list;
}

function updateActivityEmptyState(feed) {
    getElement("activity-empty").hidden = feed.childElementCount > 0;
}

// ------------------------------------------------------------------- time

function parseTimestamp(isoString) {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) {
        throw new Error(`Invalid timestamp: ${isoString}`);
    }
    return date;
}

function setTime(timeElement, isoString, format) {
    const date = parseTimestamp(isoString);
    timeElement.dateTime = date.toISOString();
    timeElement.textContent = format(date);
    timeElement.title = fullDateTimeFormat.format(date);
}

function buildTime(isoString, format) {
    const timeElement = document.createElement("time");
    setTime(timeElement, isoString, format);
    return timeElement;
}

function formatRelativeTime(date, now = new Date()) {
    const elapsed = date.getTime() - now.getTime(); // negative for the past
    const distance = Math.abs(elapsed);
    if (distance < 45 * SECOND) {
        return "just now";
    }
    if (distance < HOUR) {
        return relativeTimeFormat.format(Math.round(elapsed / MINUTE), "minute");
    }
    if (distance < DAY) {
        return relativeTimeFormat.format(Math.round(elapsed / HOUR), "hour");
    }
    if (distance < 7 * DAY) {
        return relativeTimeFormat.format(Math.round(elapsed / DAY), "day");
    }
    return shortDateFormat.format(date);
}

function formatDayHeading(date, now = new Date()) {
    const yesterday = new Date(now);
    yesterday.setDate(now.getDate() - 1);
    const key = toDayKey(date);
    if (key === toDayKey(now)) {
        return "Today";
    }
    if (key === toDayKey(yesterday)) {
        return "Yesterday";
    }
    return dayHeadingFormat.format(date);
}

// Calendar day in the viewer's time zone, e.g. "2026-12-05".
function toDayKey(date) {
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return `${date.getFullYear()}-${month}-${day}`;
}

// ---------------------------------------------------------------- helpers

function getElement(id) {
    const element = document.getElementById(id);
    if (!element) {
        throw new Error(`Status page markup is missing #${id}`);
    }
    return element;
}

function buildElement(tag, { className, text } = {}) {
    const element = document.createElement(tag);
    if (className) {
        element.className = className;
    }
    if (text !== undefined) {
        element.textContent = text;
    }
    return element;
}

function buildTag(text, tone) {
    const tag = buildElement("span", { className: "tag", text });
    tag.dataset.tone = tone;
    return tag;
}

// Decorative box; the visually hidden state text carries the meaning.
function buildCheckbox(checked) {
    const box = buildElement("span", { className: "checkbox" });
    box.setAttribute("aria-hidden", "true");
    if (checked) {
        box.dataset.checked = "";
        box.append(buildIcon("check"));
    }
    return box;
}

function buildVisuallyHidden(text) {
    return buildElement("span", { className: "visually-hidden", text });
}

function isGitHubUrl(value) {
    if (typeof value !== "string") {
        return false;
    }
    try {
        const url = new URL(value);
        return url.protocol === "https:" && url.hostname === "github.com";
    } catch {
        return false; // not a URL at all
    }
}
