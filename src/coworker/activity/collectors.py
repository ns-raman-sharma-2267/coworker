"""Background collectors that turn what you do into steps while a session is recording.

Sources (all local, all redacted by `store.record_event`):
  files   created / modified / deleted / moved files inside registered projects
  git     commits, checkouts, pulls (read from each repo's .git/logs/HEAD)
  window  which KIND of app you switched to (never window titles) and idle/back (Windows only)

The service watches the session table: it starts watching when a recording begins and stops
when it ends, so nothing is observed outside a session you started.
"""

import ctypes
import logging
import os
import sys
import threading
import time
from pathlib import Path

from . import flags
from . import store as sessions
from .redact import redact_text

logger = logging.getLogger(__name__)

POLL_SECONDS = 2.0
DEBOUNCE_SECONDS = 5.0
MAX_FILE_EVENTS = 500
IDLE_AFTER_SECONDS = 120

DEFAULT_EXCLUDES = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", "dist", "build", "target", "data",
    ".idea", ".vscode", "tmp", "temp", "logs", "log", "cache", ".cache", ".next", ".nuxt", ".vite",
    ".pytest_cache", ".ruff_cache", ".mypy_cache", "chroma_data",
}
NOISE_SUFFIXES = (".tmp", ".swp", ".swo", ".pyc", ".log", ".lock", "~")

APP_CATEGORIES = {
    "ide": ("code", "devenv", "pycharm", "idea", "webstorm", "rider", "clion", "sublime_text", "notepad++", "cursor", "windsurf"),
    "terminal": ("windowsterminal", "cmd", "powershell", "pwsh", "wt", "bash", "mintty", "conhost"),
    "browser": ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "iexplore"),
    "communication": ("slack", "teams", "ms-teams", "outlook", "zoom", "discord", "skype", "thunderbird", "telegram", "whatsapp"),
    "office": ("excel", "winword", "powerpnt", "onenote", "acrobat", "acrord32", "notion", "obsidian"),
    "files": ("explorer",),
    "coworker": ("coworker-desktop", "coworker"),
}


def categorize_app(process_name):
    name = (process_name or "").lower()
    name = name.removesuffix(".exe")
    for category, names in APP_CATEGORIES.items():
        if name in names:
            return category
    return "other"


def parse_git_log_line(line):
    """'<old> <new> Name <mail> <ts> <tz>\\t<action>: <detail>' -> (kind, action, detail) or None.
    The author is deliberately dropped."""
    if "\t" not in line:
        return None
    action_text = line.split("\t", 1)[1].strip()
    action, _, detail = action_text.partition(":")
    base = action.split("(")[0].strip().lower()
    kind = {
        "commit": "git_commit", "checkout": "git_checkout", "pull": "git_pull", "merge": "git_pull",
        "rebase": "git_rebase", "reset": "git_reset", "clone": "git_clone",
    }.get(base, "git_other")
    return kind, action.strip(), redact_text(detail.strip(), 200)


def last_line(path, block=4096):
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - block))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    return next((ln for ln in reversed(lines) if ln.strip()), "")


def relevant_path(relative, excludes):
    """Skip excluded folders and editor/build noise."""
    parts = Path(relative).parts
    if not parts or any(part in excludes for part in parts[:-1]):
        return False
    return not parts[-1].lower().endswith(NOISE_SUFFIXES)


class WindowProbe:
    """Foreground app + idle seconds on Windows; returns None elsewhere or on any failure."""

    def __call__(self):
        if sys.platform != "win32":
            return None
        try:
            import psutil

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

            info = LASTINPUTINFO()
            info.cbSize = ctypes.sizeof(LASTINPUTINFO)
            user32.GetLastInputInfo(ctypes.byref(info))
            idle = max(0.0, (kernel32.GetTickCount() - info.dwTime) / 1000.0)

            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
            name = psutil.Process(pid.value).name() if pid.value else ""
            return {"app": os.path.splitext(name)[0] or "unknown", "category": categorize_app(name), "idle": idle}
        except Exception:  # noqa: BLE001 - probing must never raise
            return None


class CollectorService:
    def __init__(self, store, *, window_probe=None, observer_factory=None, excludes=None):
        self.store = store
        self.window_probe = window_probe or WindowProbe()
        self.observer_factory = observer_factory
        self.excludes = set(excludes) if excludes is not None else _configured_excludes()
        self._stop = threading.Event()
        self._thread = None
        self._observer = None
        self._session_id = None
        self._roots = {}
        self._seen = {}
        self._file_events = 0
        self._last_app = None
        self._idle = False

    # ---- lifecycle ----------------------------------------------------------------
    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="activity-collectors", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._end()

    def _loop(self):
        while not self._stop.wait(POLL_SECONDS):
            try:
                self.tick()
            except Exception:
                logger.exception("Activity collector tick failed")

    def tick(self):
        session = sessions.current(self.store)
        active = session is not None and session["status"] in sessions.ACTIVE
        if active and session["id"] != self._session_id:
            self._begin(session["id"])
        elif not active and self._session_id is not None:
            self._end()
        if active and session["status"] == "recording" and flags.is_enabled(self.store, "learning.window_tracking"):
            self._poll_window()

    def _begin(self, session_id):
        self._end()
        self._session_id = session_id
        self._seen.clear()
        self._file_events = 0
        self._last_app = None
        self._idle = False
        self._roots = {}
        for project in self.store.list_projects():
            root = Path(project["path"])
            if root.is_dir():
                self._roots[str(root.resolve())] = (project["id"], project["name"])
        self._observer = self._make_observer()

    def _end(self):
        observer, self._observer = self._observer, None
        self._session_id = None
        if observer is not None:
            try:
                observer.stop()
                observer.join(timeout=2)
            except Exception:  # noqa: BLE001
                pass

    def _make_observer(self):
        if not self._roots:
            return None
        try:
            if self.observer_factory:
                observer = self.observer_factory()
            else:
                from watchdog.events import FileSystemEventHandler
                from watchdog.observers import Observer

                outer = self

                class Handler(FileSystemEventHandler):
                    def on_any_event(self, event):
                        outer.handle_fs_event(event.event_type, event.src_path, event.is_directory)

                observer = Observer()
                for root in self._roots:
                    observer.schedule(Handler(), root, recursive=True)
            observer.start()
            return observer
        except Exception:
            logger.exception("Could not start the file watcher")
            return None

    # ---- files + git --------------------------------------------------------------
    def _project_for(self, path):
        full = os.path.abspath(path)
        for root, (project_id, name) in self._roots.items():
            if full == root or full.startswith(root + os.sep):
                return root, project_id, name, os.path.relpath(full, root)
        return None

    def handle_fs_event(self, event_type, path, is_directory=False):
        if is_directory or event_type not in ("created", "modified", "deleted", "moved"):
            return
        found = self._project_for(path)
        if found is None:
            return
        root, project_id, name, relative = found
        normalized = relative.replace(os.sep, "/")
        if normalized == ".git/logs/HEAD":
            parsed = parse_git_log_line(last_line(path))
            if parsed:
                kind, action, detail = parsed
                self._record("git", kind, {"action": action, "detail": detail, "project": name}, project_id, key=("git", detail, action))
            return
        if normalized.startswith(".git/") or not relevant_path(relative, self.excludes):
            return
        if self._file_events >= MAX_FILE_EVENTS:
            return
        if self._record("files", "file_changed", {"path": normalized, "change": event_type, "project": name}, project_id, key=("f", normalized)):
            self._file_events += 1

    def _record(self, source, kind, payload, project_id, key):
        now = time.monotonic()
        if now - self._seen.get(key, -1e9) < DEBOUNCE_SECONDS:
            return False
        self._seen[key] = now
        return sessions.record_event(self.store, source, kind, payload, project_id)

    # ---- window / idle ------------------------------------------------------------
    def _poll_window(self):
        probe = self.window_probe()
        if not probe:
            return
        if probe["idle"] >= IDLE_AFTER_SECONDS:
            if not self._idle:
                self._idle = True
                sessions.record_event(self.store, "window", "went_idle", {"seconds": int(probe["idle"])})
            return
        sessions.touch(self.store)  # the user is at the keyboard: not a forgotten recording
        if self._idle:
            self._idle = False
            sessions.record_event(self.store, "window", "back_from_idle", {})
        if probe["app"] != self._last_app:
            self._last_app = probe["app"]
            sessions.record_event(self.store, "window", "app_switch", {"app": probe["app"], "category": probe["category"]})


def _configured_excludes():
    try:
        from ..config import CFG

        return set(CFG["index"]["exclude_dirs"]) | DEFAULT_EXCLUDES
    except Exception:  # noqa: BLE001
        return set(DEFAULT_EXCLUDES)
