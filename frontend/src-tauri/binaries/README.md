Place the platform-specific bundled API executable here for release packaging
(for example, `coworker-api-x86_64-pc-windows-msvc.exe`). It must implement
`python -m coworker.api`'s `COWORKER_READY:<port>` stdout handshake. Set
`COWORKER_API_EXECUTABLE` to use a separately located executable during testing.

The source checkout intentionally contains no compiled sidecar. The desktop
application falls back to the repository's Python environment for development.
