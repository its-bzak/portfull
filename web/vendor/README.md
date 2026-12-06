# Vendored browser code

Third-party files served as they are, so the page needs no CDN and no build step.

## socket.io.esm.min.js

The Socket.IO browser client, **socket.io-client 4.8.4** (MIT, see `socket.io-client.LICENSE`). Version 4.x matches the server's python-socketio 5.x.

- **Source:** `package/dist/socket.io.esm.min.js` from https://registry.npmjs.org/socket.io-client/-/socket.io-client-4.8.4.tgz
- **Integrity:** the tarball matched the registry's `sha512-7wjKAvVXYOJsbmUgkWbnhPD4bFpkqrUR0++XOjpGFmqDqsqV1CI93VTraeExLxpjxEqrWgFoSRZu1ihjLWfkAA==` before the file was copied (2026-12-06).
- **One change:** the last line, `//# sourceMappingURL=socket.io.esm.min.js.map`, was removed. The map isn't vendored, so DevTools would request a file that doesn't exist.

To update it:
1. Download the new tarball.
2. Check its sha512 against `npm view socket.io-client@<version> dist.integrity`.
3. Copy the same file, without the source-map line.
4. Update the version here and in `web/live.js`'s comment.
