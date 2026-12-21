# Coworker

Coworker is a local project chat application integrated with the existing Python
retrieval package. The desktop client registers only folders explicitly selected
with its folder picker. It stores project metadata and conversations in SQLite
and keeps its rebuildable ChromaDB index under the current user's application
data directory. Source files are read-only.

## Development

Requirements: Python 3.12+, `uv`, Node.js/npm. Claude CLI is preferred for
answer generation; Copilot CLI is the fallback. The selected CLI must already
be installed and authenticated.

1. Install Python dependencies and start the local API from the repository root:

   ```powershell
   uv sync
   uv run python -m coworker.api
   ```

   The API binds to `127.0.0.1:8000` and stores its SQLite/ChromaDB data outside
   the installation tree (`%LOCALAPPDATA%/Coworker` on Windows). Set
   `COWORKER_APP_DATA_DIR` to choose another app-data location. Existing
   `config.toml` and `data/` paths remain available to the original development
   indexer workflow.

2. In another terminal, install and run the React client:

   ```powershell
   Set-Location frontend
   npm install
   npm run dev
   ```

   Open the localhost URL printed by Vite. In browser development mode, the
   Add Folder button opens the operating system folder picker through the local
   API. In the packaged Tauri app, it uses Tauri's native dialog plugin.

3. Run checks:

   ```powershell
   uv run pytest
   Set-Location frontend
   npm test
   npm run build
   ```

Indexing runs in a background task and can take time on a project's first
index, when the local embedding model may need to download. Chat retrieval is
filtered by the selected registered project's stable ID. For questions that
need more than indexed excerpts, chat can inspect the selected folder with
read-only file and search tools and cite project-relative paths and line
numbers. The configured Claude or Copilot CLI may send project context to its
AI provider; it cannot edit project files, run project commands, or access the
network through the app.

The **Review with agents** action combines a local static scan with read-only
architecture, anomaly, and test/fix reviews by the configured CLI. The static
scan maps project manifests and integration points, checks Python and
JavaScript/TypeScript relative-import cycles and unresolved imports, and
reports TODO markers and large files with source locations. Generated/dependency
directories and file types excluded by `config.toml` are not scanned. The CLI
agents inspect the selected project but cannot modify files, run project
commands, or access the network through the app. Project context may be sent
to the configured AI provider.

## Tauri packaging

The Tauri v2 project and lifecycle manager are in `frontend/src-tauri`. The
Rust desktop app starts the API as a child process, reads its ready-port
handshake, and stops it on exit. Development falls back to the repository's
Python environment. A platform-specific packaged API executable must be built
and placed in `frontend/src-tauri/binaries/` for a standalone release; no
compiled sidecar is included in source control.

## MCP server

Every capability of the local API (projects, indexing, chats, agents, jobs,
reports, settings, terminal) is also exposed as MCP tools over stdio, so MCP
clients can use Coworker without HTTP:

```powershell
uv run coworker-mcp
```

`.mcp.json` registers it for Claude Code. Differences from the HTTP API:
streaming endpoints return the final result, and `agent_message` cannot ask for
interactive approval, so commands needing confirmation are denied. The HTTP API
remains for the desktop UI.
