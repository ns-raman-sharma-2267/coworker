#!/usr/bin/env bash
# Launch the Coworker desktop app (Tauri). Tauri starts the Vite dev server
# and spawns the Python API itself (from .venv), so nothing else is needed.
# Usage: ./run.sh [desktop|api|web|scheduler|service]   (default: desktop)
#   service = register the background scheduler task (add -Uninstall to remove)
set -euo pipefail

cd "$(dirname "$0")"

case "${1:-desktop}" in
  desktop)
    uv sync
    cd frontend
    [ -d node_modules ] || npm install
    npm run tauri dev
    ;;
  api)  uv run coworker-api ;;
  scheduler) uv run coworker-scheduler ;;
  # Fully quit any running Coworker first: the Python API is not hot-reloaded, so an old
  # one keeps serving old endpoints (e.g. project modes/terminal) until restarted.
  service) powershell.exe -ExecutionPolicy Bypass -File scripts/install-background-service.ps1 "${@:2}" ;;
  web)  cd frontend && { [ -d node_modules ] || npm install; } && npm run dev ;;
  *)    echo "Usage: $0 [desktop|api|web|scheduler|service]" >&2; exit 1 ;;
esac
