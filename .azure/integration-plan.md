# Integration hand-off

- **Backend:** repository root; `uv run python -m coworker.api` (or `uv run coworker-api`); default `127.0.0.1:8000`; readiness `GET /api/health`; build `uv sync`; app data defaults to the per-user Coworker data directory, override with `COWORKER_APP_DATA_DIR`.
- **Frontend:** `frontend/`; run from that directory: `npm run build`; dev `npm run dev`; live API client seam `frontend/src/api/client.ts`; typed contracts `frontend/src/api/types.ts`; no mock client, mock datasets, preview-state switcher, or duplicate mock types are present.
- **Routes:** `GET /api/health`; `GET /api/projects`; `POST /api/projects`; `POST /api/projects/{projectId}/index`; `GET /api/projects/{projectId}/index-status`; `GET /api/projects/{projectId}/chats`; `POST /api/projects/{projectId}/chats`; `GET /api/projects/{projectId}/chats/{chatId}/messages`; `POST /api/projects/{projectId}/chats/{chatId}/messages`. Development folder-picker fallback: `GET /api/folder-picker`.
- **Database:** local SQLite at `<app-data>/coworker.sqlite3`; schema initialization in `src/coworker/storage/sqlite.py`; Python `sqlite3` (no separate migration tool/directory yet); ChromaDB at `<app-data>/chroma`; **create no seed data**.
- **Shared types:** TypeScript API contracts in `frontend/src/api/types.ts`; no shared cross-language package.
- **Services:** local FastAPI + React/Vite/Tauri; both Essential. No Azure services. Claude CLI first, Copilot CLI fallback. No source-folder writes.
