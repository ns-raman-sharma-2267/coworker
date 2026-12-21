#!/usr/bin/env bash
# Registers a per-user login service that runs the Coworker scheduler with no window,
# so scheduled pulls, update watches, reports and audits keep running when the app is closed.
#
#   ./scripts/install-background-service.sh              # install (or update) and start now
#   ./scripts/install-background-service.sh uninstall    # stop and remove
#   ./scripts/install-background-service.sh install /my/data/dir
#
# Linux -> systemd user unit, macOS -> launchd agent, Windows (Git Bash) -> the .cmd sibling.
# Runs as YOU (no root needed) and uses the desktop app's data folder so both share one schedule.
set -euo pipefail

ACTION="${1:-install}"
case "$ACTION" in -Uninstall|--uninstall) ACTION=uninstall ;; esac
[ "$ACTION" = install ] || [ "$ACTION" = uninstall ] || { echo "Usage: $0 [install|uninstall] [data-dir]" >&2; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
OS="$(uname -s)"

case "$OS" in
  MINGW*|MSYS*|CYGWIN*)
    exec cmd.exe //c "$(cygpath -w "$SCRIPT_DIR/install-background-service.cmd")" "$ACTION" ${2:+"$2"}
    ;;
  Darwin) DEFAULT_DATA="$HOME/Library/Application Support/com.coworker.local" ;;
  *)      DEFAULT_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/com.coworker.local" ;;
esac
DATA_DIR="${2:-$DEFAULT_DATA}"

NAME="coworker-scheduler"
PY="$REPO_ROOT/.venv/bin/python"

if [ "$OS" = Darwin ]; then
  PLIST="$HOME/Library/LaunchAgents/com.coworker.scheduler.plist"
  if [ "$ACTION" = uninstall ]; then
    launchctl unload "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed launch agent 'com.coworker.scheduler'."
    exit 0
  fi
  [ -x "$PY" ] || { echo "Missing $PY - run 'uv sync' in $REPO_ROOT first." >&2; exit 1; }
  mkdir -p "$DATA_DIR" "$(dirname "$PLIST")"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.coworker.scheduler</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>-m</string><string>coworker.scheduler_service</string></array>
  <key>WorkingDirectory</key><string>$REPO_ROOT</string>
  <key>EnvironmentVariables</key><dict><key>COWORKER_APP_DATA_DIR</key><string>$DATA_DIR</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>300</integer>
</dict></plist>
EOF
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
  echo "Installed and started 'com.coworker.scheduler'. Data folder: $DATA_DIR"
else
  UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  UNIT="$UNIT_DIR/$NAME.service"
  if [ "$ACTION" = uninstall ]; then
    systemctl --user disable --now "$NAME.service" 2>/dev/null || true
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "Removed systemd user service '$NAME'."
    exit 0
  fi
  [ -x "$PY" ] || { echo "Missing $PY - run 'uv sync' in $REPO_ROOT first." >&2; exit 1; }
  mkdir -p "$DATA_DIR" "$UNIT_DIR"
  cat > "$UNIT" <<EOF
[Unit]
Description=Coworker background scheduler (pull / watch / report / audit)
StartLimitIntervalSec=0

[Service]
WorkingDirectory=$REPO_ROOT
Environment="COWORKER_APP_DATA_DIR=$DATA_DIR"
ExecStart=$PY -m coworker.scheduler_service
Restart=on-failure
RestartSec=300

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "$NAME.service"
  echo "Installed and started '$NAME'. Data folder: $DATA_DIR"
  echo "Tip: run 'loginctl enable-linger \$USER' to keep it running when you are logged out."
fi
echo "Secrets (SMTP password, GITHUB_TOKEN) are read from $REPO_ROOT/.env"
