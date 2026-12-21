# Project Plan

**Status**: Approved
**Created**: 2026-11-06
**Mode**: AUGMENT

---

## 1. Project Overview

**Goal**: Turn the existing Coworker Python retrieval package into a locally packaged Tauri desktop chat app. Users explicitly browse for local folders to add as projects, index and ask questions within a selected project, and keep project-scoped chat history in SQLite. The project is designed so that every module is independently testable.

**App Type**: SPA + API

**API Login**: No

**Mode**: AUGMENT

**Deployment Plan**: No deployment plan found

---

## 2. Coworker API — Backend

| Component | Technology |
|-----------|-----------|
| **Language** | Python |
| **Runtime** | CPython |
| **Package Manager** | uv |
| **Test Runner** | pytest |
| **Mocking Library** | unittest.mock |
| **Test Command** | `uv run pytest` |
| **Orchestration** | docker-compose |

Keep the FastAPI service on-device as a Tauri-managed sidecar: it binds only to loopback, reports a ready port to the desktop client, and is stopped when the app exits. During development, run the API in the repository's Python environment; package the API as a Tauri sidecar for desktop releases. Preserve and adapt `src/coworker/indexer.py`, `src/coworker/ask.py`, and the existing Claude/Copilot CLI adapters rather than introducing a hosted model service.

Add an app-owned local project registry containing each user-approved folder path, display name, stable project ID, and indexing state. This registry is the source of truth for which folders this app has registered; expose that information (including whether a folder is indexed, indexing, or needs indexing) through project metadata so the app can answer questions about its own registered/indexed projects. The folder picker is the only project-add flow; index only registered folders, preserve each project's identity in ChromaDB metadata, and never move or modify source files. Reuse the configured extension/exclusion/size filters, incremental content hashes, chunking, and retrieval behavior. Run indexing in a background task and expose its state to the UI. A user's chosen folder is data, not an instruction to expand access to unrelated paths.

`coworker.ask` answers must be grounded only in retrieved content from the selected, registered project and supported app-owned metadata (for example, the project registry and its indexing state). Pass the selected project ID explicitly through retrieval and answer generation, filter all retrieval by that ID, and keep project metadata distinct from retrieved document excerpts. The app's registered-project list and indexed state describe only what the app itself has registered or indexed; they are not claims about the assistant/CLI host's working directory or general filesystem access. Never infer app access or registration from the host working directory, CLI session facts, or a retrieved excerpt, and never claim access to an unregistered path. When neither selected-project content nor supported app metadata can answer a question, respond clearly that the app cannot determine it from the available project content or app metadata rather than inventing session or filesystem facts. Present retrieved excerpts as citations to retrieved project content, never as proof of app-level access.

Use the existing local persistent ChromaDB collection for vectors and SQLite in the per-user application data directory for chats, messages, and project metadata. Move writable runtime data out of the installation directory; keep the Python package's current `data/` and `config.toml` development workflow usable. SQLite is the chat source of truth; ChromaDB remains a rebuildable retrieval index.

Add automated tests for app-grounded answering and project isolation: verify registry/current-project metadata accurately reports only registered folders and their indexing state; verify `coworker.ask` receives only the explicitly selected project's retrieved context and supported metadata; verify chunks from another project (including same-named files) cannot enter the answer context; verify excerpts are not treated as proof of filesystem access; and verify unsupported questions return an explicit cannot-determine response without fabricated host/session facts.

Answers continue through the existing CLI adapter selection (Claude CLI first, Copilot CLI fallback). The application requires one supported CLI to be installed and authenticated by its user; provider credentials and sign-in flows are not part of this app. Return retrieved source paths with answers. No indexing or chat work should block the API event loop.

---

## 3. Desktop Client — Frontend

| Component | Technology |
|-----------|-----------|
| **Language** | TypeScript |
| **Framework** | React + Vite, wrapped and packaged with Tauri |
| **Package Manager** | npm |
| **Test Runner** | vitest |
| **Mocking Library** | vi.mock |
| **Test Command** | `npm test` |

The client owns the native folder-selection experience, project list, index progress and project-scoped chats. It calls only the local FastAPI sidecar. Make app-registered folders and their indexing states visibly distinct from retrieved-content citations; never imply that a displayed excerpt proves access to other files or to the host filesystem. Show a clear empty state before any folder is added, a retryable indexing/API error state, and loading progress while a project is being indexed or a response is being generated. Do not silently add a default folder or upload source files.

---

## 4. Services Required

| Azure Service | Role in App | Environment Variable | Default Value (Local) | Classification |
|---------------|------------|---------------------|----------------------|----------------|
| No Azure services | The app runs on the user's desktop; selected folders, SQLite chats, and the ChromaDB index remain local. | — | — | Not applicable |

---

## 5. Prerequisites

Version detection was run in the current environment. ✅ means positively detected; ❓ means the installed state/version could not be confirmed. Double-check every ❓ before building.

### Run

| Tool | Service(s) | Installed | Version |
|------|------------|-----------|---------|
| Node.js | Desktop Client | ✅ | v22.19.0 |
| npm | Desktop Client | ✅ | 10.9.3 |
| Python | Coworker API | ✅ | 3.14.3 |
| uv | Coworker API | ✅ | 0.10.10 |
| Rust toolchain (rustc, cargo) | Desktop Client (Tauri) | ❓ | rustup is present, but no default Rust toolchain is configured |
| Tauri CLI (`@tauri-apps/cli`) | Desktop Client | ❓ | Not confirmed in this workspace |
| Windows C++ Build Tools | Desktop Client (Tauri) | ❓ | Not confirmed |
| WebView2 Runtime | Desktop Client (Tauri) | ❓ | Not confirmed |

### Debug

| Tool | Service(s) | Installed | Version |
|------|------------|-----------|---------|
| VS Code Python extension (`ms-python.python`) | Coworker API | ✅ | 2026.10.0 |
| VS Code JavaScript/TypeScript debugger | Desktop Client | ❓ | Not confirmed by the installed-extension scan |
| VS Code Rust Analyzer extension | Desktop Client (Tauri) | ❓ | Not confirmed by the installed-extension scan |

---

## 6. Design System & UI

**Component Library**: Fluent UI v9
**Style Direction**: A focused, desktop-first workspace with a quiet neutral canvas, compact project navigation, crisp separators, and restrained blue accents. Use clear hierarchy and fast-scanning conversation surfaces rather than a marketing-style dashboard.
**Typography**: Segoe UI Variable, system-ui

### Color Palette

| Token | Hex | Usage |
|-------|-----|-------|
| `primary` | `#2563EB` | Add-folder and send-message actions, selected project and active controls |
| `accent` | `#0F766E` | Indexing progress and source-reference highlights |
| `surface` | `#F5F7FA` | Main project and conversation canvas |
| `text` | `#182230` | Project names, questions, answers, and headings |
| `muted` | `#667085` | File paths, timestamps, index details, and secondary labels |
| `border` | `#D9E0E8` | Project separators, conversation boundaries, and input outlines |

### Pages

| Page | Route | Purpose | Layout |
|------|-------|---------|--------|
| Projects | `/` | Browse the local project registry, add a folder through the native picker, and see indexing state. | `header, sidebar, main, card-list, actions` |
| Project Chat | `/projects/:projectId` | Review a selected project's chats, ask a question, inspect the answer and source paths, and start a new conversation. | `header, sidebar, main, tabs, list, form` |

### Sample Content

The following rows are illustrative UI preview fixtures only; they are not claims about folders registered or indexed on any user's machine. At runtime, render only the current app-owned project registry and project-scoped conversation data.

Projects — illustrative registered-project fixture:
| Project | Location label | Index state | Last activity |
|---------|----------------|-------------|---------------|
| Coworker | Local folder | Ready | Index uses incremental content hashes |
| Design system | Local folder | Needs indexing | Not indexed yet |
| Operations API | Local folder | Indexing | Scanning selected project files |

Project Chat — illustrative conversation fixture:
| Chat title | Latest question | Context | State |
|------------|-----------------|---------|-------|
| File indexing | How are files chunked? | `src/coworker/indexer.py` · 1,800 characters with 200-character overlap | Answered |
| CLI adapter | Which model CLI is selected? | `src/coworker/cli/__init__.py` · Claude first, Copilot fallback | Answered |
| Retrieval scope | Can I limit search to a project? | `src/coworker/indexer.py` · project metadata filter | Ready |

Composer defaults: selected project · current conversation · answer sources visible.

---

## 7. Project Structure

```text
coworker/
├── .azure/
│   └── project-plan.md
├── src/
│   └── coworker/
│       ├── api/                      # FastAPI app, routes, request/response schemas
│       ├── storage/                  # SQLite project/chat repositories
│       ├── indexer.py                # Adapted folder-scoped ChromaDB indexing/retrieval
│       ├── ask.py                    # Existing answer composition and source citations
│       └── cli/                      # Existing Claude/Copilot adapters
├── frontend/
│   ├── src/
│   │   ├── api/                      # Typed loopback API client
│   │   ├── components/
│   │   └── pages/                    # Projects and Project Chat
│   └── src-tauri/
│       ├── src/                      # Tauri startup, folder picker, sidecar lifecycle
│       ├── binaries/                 # Packaged Coworker API sidecar
│       └── tauri.conf.json
├── tests/
│   ├── api/                      # Registry metadata and selected-project answer-scope tests
│   ├── storage/
│   ├── indexer/                  # Project-ID retrieval isolation tests
│   └── ask/                      # Grounding, cannot-determine, and no-host-access-claims tests
├── config.toml                       # Existing development configuration
└── pyproject.toml                    # Existing Python project and dependencies
```

---

## 8. Route Definitions

All routes are served by the on-device FastAPI sidecar. Chat messages and project metadata are persisted in SQLite; vectors and source references use the local ChromaDB index. Errors use `{ "error": { "code": "...", "message": "...", "details": null } }`.

| # | Method | Path | Description | Request Body | Response Body | Status Codes |
|---|--------|------|-------------|-------------|--------------|-------------|
| 1 | GET | `/api/health` | Sidecar readiness check | — | `{ status }` | 200, 503 |
| 2 | GET | `/api/projects` | List only app-registered local projects, including their registered folder paths and index states (not host working-directory or general filesystem state) | — | `{ projects: [{ id, name, path, indexStatus }] }` | 200 |
| 3 | POST | `/api/projects` | Register a folder chosen by the desktop folder picker | `{ name, path }` | `{ project }` | 201, 400, 409 |
| 4 | POST | `/api/projects/{projectId}/index` | Start or refresh indexing for that project | — | `{ jobId, status }` | 202, 404, 409 |
| 5 | GET | `/api/projects/{projectId}/index-status` | Read indexing progress and result | — | `{ status, indexed, skipped, removed }` | 200, 404 |
| 6 | GET | `/api/projects/{projectId}/chats` | List chats for a project | — | `{ chats: [...] }` | 200, 404 |
| 7 | POST | `/api/projects/{projectId}/chats` | Create a project-scoped chat | `{ title? }` | `{ chat }` | 201, 404 |
| 8 | GET | `/api/projects/{projectId}/chats/{chatId}/messages` | Load persisted conversation messages and citations | — | `{ messages: [...] }` | 200, 404 |
| 9 | POST | `/api/projects/{projectId}/chats/{chatId}/messages` | Save a question, retrieve only the selected registered project's context, ground the answer in that content or supported app metadata, and return citations separately from app-owned registry metadata; state cannot determine when unsupported | `{ content }` | `{ message, answer, sources: [...], projectContext: { id, name, registeredPath, indexStatus } }` | 201, 404, 422, 503 |

---

## 9. Next Steps

1. Run **azure-project-scaffold** to execute this plan
2. Run **azure-project-integrate** to wire the frontend to live data, smoke-test the backend, and create the migrations
3. Run **azure-debug-plan** → **azure-debug-generate** for Docker emulators and VS Code debugging
4. Run the **azure-deploy** agent when ready; it uses **azure-app-onboard** for architecture, cost estimation, IaC generation, provisioning, and health verification
