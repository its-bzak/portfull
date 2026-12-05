// Entry point for the status page. render.js turns data into DOM; this module
// decides where the data comes from.
import { demoProject } from "./demo-data.js";
import { renderConnectionStatus, renderProject } from "./render.js";

// Until the API and Socket.IO exist, the page renders sample data.
// Later: fetch(`/api/projects/${slug}`) for the initial state, then a Socket.IO
// handler (in its own module) calls prependActivityItem() for each new event
// and renderConnectionStatus() as the connection changes.
renderProject(demoProject);
renderConnectionStatus("demo");
