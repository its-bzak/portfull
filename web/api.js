// Loads a project's status page data from the API. HTTP details stay here;
// index.js decides what to show for each result, and render.js draws it.
//
// fetchProject() never throws. It resolves to one of:
//   { kind: "project", project }  the project, shaped like demoProject
//   { kind: "no-database" }       the server runs without a database
//   { kind: "not-found" }         no project has this slug
//   { kind: "error" }             anything else: network, server, proxy

// Sent with the 503 only when DATABASE_URL isn't set (app/api.py).
const NO_DATABASE_CODE = "database_not_configured";

export async function fetchProject(slug) {
    let response;
    try {
        response = await fetch(`/api/projects/${encodeURIComponent(slug)}`, {
            headers: { Accept: "application/json" },
        });
    } catch (error) {
        console.error("Couldn't reach the server:", error);
        return { kind: "error" };
    }

    if (response.ok) {
        try {
            return { kind: "project", project: await response.json() };
        } catch (error) {
            console.error("The server's answer wasn't JSON:", error);
            return { kind: "error" };
        }
    }
    if (response.status === 404) {
        return { kind: "not-found" };
    }
    // Hosts answer 503 themselves while the app is down or restarting, so a
    // 503 means "no database" only with the API's own code. Otherwise the page
    // would show sample data where a client expects their project.
    if (response.status === 503 && (await readErrorCode(response)) === NO_DATABASE_CODE) {
        return { kind: "no-database" };
    }
    return { kind: "error" };
}

async function readErrorCode(response) {
    try {
        const body = await response.json();
        return body?.code ?? null;
    } catch {
        return null; // a proxy's HTML error page, for example
    }
}
