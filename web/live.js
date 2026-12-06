// Live updates for a status page, over Socket.IO. This module only talks to
// the server: index.js decides what to show, and render.js draws it.
//
// The client is socket.io-client 4.8.4, vendored in vendor/ (see its README).
import { io } from "./vendor/socket.io.esm.min.js";

// Sent by the server (app/live.py) after a delivery for the project is stored:
// { activity: [new items, shaped like the API's], repositories: [all of them] }.
const UPDATE_EVENT = "project-update";

// Subscribes to a project's updates, on the page's own origin. Calls:
//   onUpdate(update)           for each update
//   onConnectionChange(state)  with "live", "reconnecting" or "offline"
//   onReconnected()            after a reconnect, when updates may have been missed
export function subscribeToProject(slug, { onUpdate, onConnectionChange, onReconnected }) {
    const socket = io({ auth: { project: slug } });
    let connectedBefore = false;

    socket.on("connect", () => {
        onConnectionChange("live");
        if (connectedBefore) {
            onReconnected();
        }
        connectedBefore = true;
    });

    socket.on("disconnect", (reason) => {
        // The client reconnects by itself unless the server closed the
        // connection on purpose; then it has to ask again.
        if (reason === "io server disconnect") {
            socket.connect();
        }
        onConnectionChange("reconnecting");
    });

    socket.on("connect_error", (error) => {
        // While socket.active, the client keeps retrying. Otherwise the server
        // refused the connection, and retrying the same request won't help.
        if (socket.active) {
            onConnectionChange("reconnecting");
        } else {
            console.error("The server refused live updates:", error.message);
            onConnectionChange("offline");
        }
    });

    socket.on(UPDATE_EVENT, onUpdate);
    return socket;
}
