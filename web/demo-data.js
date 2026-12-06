// Sample data for the Acme Bakery demo, shaped like the
// GET /api/projects/<slug> response (app/status_page.py). The page shows it
// only when the server runs without a database.
//
// Activity titles arrive already written in plain English: translating GitHub
// events into client wording belongs in the backend, where pytest can cover it.
// Timestamps are UTC ISO strings, generated relative to now so the demo always
// looks recent.

const MINUTE = 60 * 1000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function timeAgo(milliseconds) {
    return new Date(Date.now() - milliseconds).toISOString();
}

export const demoProject = {
    slug: "acme-bakery",
    name: "Acme Bakery",
    summary: "New website with online ordering",
    // Set manually by the developer: on_track | needs_attention | paused
    status: "on_track",
    updatedAt: timeAgo(12 * MINUTE),

    // One entry per connected GitHub repository, under a client-friendly name.
    // checks: passing | failing | pending
    repositories: [
        { displayName: "Website", checks: "passing" },
        { displayName: "Online ordering", checks: "passing" },
        { displayName: "Mobile app", checks: "failing" },
    ],

    // Entered manually by the developer. state: done | in_progress | upcoming
    milestones: [
        { title: "Design", state: "done" },
        { title: "Menu pages", state: "done" },
        { title: "Online ordering", state: "in_progress" },
        { title: "Payments", state: "upcoming" },
        { title: "Launch", state: "upcoming" },
    ],

    // Messages from the developer, newest first. Each is a GitHub comment that
    // starts with /update; author is the commenter's GitHub username. body is
    // plain text, and its line breaks are shown.
    notes: [
        {
            id: 6,
            body: "The online ordering form is nearly ready and is being reviewed now. Next we connect card payments, so customers can pay when they order.",
            author: "jordan-dev",
            createdAt: timeAgo(DAY + HOUR),
        },
        {
            id: 5,
            body: "The menu pages are live! Every dish has its photo and price, and the whole menu works on phones too.",
            author: "jordan-dev",
            createdAt: timeAgo(3 * DAY),
        },
        {
            id: 4,
            body: "A heads-up: the mobile app's sign-in screen has a bug on some Android phones. It doesn't affect the website, and the fix is planned for next week.",
            author: "jordan-dev",
            createdAt: timeAgo(6 * DAY),
        },
        {
            id: 3,
            body: "We've started on online ordering.\nFirst the order form, then the kitchen's view of incoming orders.",
            author: "jordan-dev",
            createdAt: timeAgo(10 * DAY),
        },
        {
            id: 2,
            body: "The designs are signed off. Thank you for the quick feedback! Next we build the menu pages.",
            author: "jordan-dev",
            createdAt: timeAgo(14 * DAY),
        },
        {
            id: 1,
            body: "Welcome! This page shows how your project is going. I'll post an update here each time a stage moves forward.",
            author: "jordan-dev",
            createdAt: timeAgo(18 * DAY),
        },
    ],

    // kind is the client-facing category; the GitHub event it comes from:
    //   work_saved       push
    //   review_started   pull request opened
    //   feature_finished pull request merged
    //   item_added       issue opened
    //   item_resolved    issue closed
    //   checks_passed    CI succeeded
    //   checks_failed    CI failed
    activity: [
        { id: 9, kind: "checks_failed", repository: "Mobile app", title: "Automated checks spotted a problem; the team is on it", occurredAt: timeAgo(12 * MINUTE) },
        { id: 8, kind: "feature_finished", repository: "Online ordering", title: "Finished and added: Online ordering form", occurredAt: timeAgo(40 * MINUTE) },
        { id: 7, kind: "checks_passed", repository: "Online ordering", title: "Automated checks passed", occurredAt: timeAgo(45 * MINUTE) },
        { id: 6, kind: "review_started", repository: "Online ordering", title: "Ready for review: Online ordering form", occurredAt: timeAgo(3 * HOUR) },
        { id: 5, kind: "work_saved", repository: "Website", title: "3 changes saved to the Website", occurredAt: timeAgo(5 * HOUR) },
        { id: 4, kind: "item_resolved", repository: "Website", title: "Resolved: Menu prices showed without tax", occurredAt: timeAgo(DAY + 2 * HOUR) },
        { id: 3, kind: "item_added", repository: "Website", title: "Added to the list: Menu prices showed without tax", occurredAt: timeAgo(DAY + 6 * HOUR) },
        { id: 2, kind: "work_saved", repository: "Mobile app", title: "5 changes saved to the Mobile app", occurredAt: timeAgo(2 * DAY + HOUR) },
        { id: 1, kind: "feature_finished", repository: "Website", title: "Finished and added: Menu pages", occurredAt: timeAgo(3 * DAY) },
    ],

    // Only a playground (a public demo, docs/playground.md) has this:
    // { repositoryUrl, newIssueUrl }, for its "Try it live" link.
    playground: null,
};
