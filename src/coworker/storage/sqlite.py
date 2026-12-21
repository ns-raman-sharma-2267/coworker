import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from ..locks import FileLock
from ..modes import DEFAULT_SETTINGS, normalize_mode


def app_data_dir():
    override = os.environ.get("COWORKER_APP_DATA_DIR")
    if override:
        location = Path(override).expanduser()
    elif sys.platform == "win32":
        location = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        location /= "Coworker"
    elif sys.platform == "darwin":
        location = Path.home() / "Library/Application Support/Coworker"
    else:
        location = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        location /= "coworker"
    location.mkdir(parents=True, exist_ok=True)
    return location


def utc_now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path=None):
        self.data_dir = Path(path) if path else app_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "coworker.sqlite3"
        self.initialize()

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self):
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL UNIQUE,
                    index_status TEXT NOT NULL DEFAULT 'needs_indexing',
                    indexed INTEGER NOT NULL DEFAULT 0,
                    skipped INTEGER NOT NULL DEFAULT 0,
                    removed INTEGER NOT NULL DEFAULT 0,
                    index_error TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_settings (
                    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    settings_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS chats_project_updated
                    ON chats(project_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS messages_chat_created
                    ON messages(chat_id, created_at);
                """
            )
            existing = {row["name"] for row in db.execute("PRAGMA table_info(projects)")}
            for column, ddl in (
                ("progress_done", "INTEGER NOT NULL DEFAULT 0"),
                ("progress_total", "INTEGER NOT NULL DEFAULT 0"),
                ("progress_file", "TEXT"),
                ("started_at", "TEXT"),
            ):
                if column not in existing:
                    db.execute(f"ALTER TABLE projects ADD COLUMN {column} {ddl}")
            # A fresh process has no indexing jobs; any 'indexing' row is left over from a
            # killed run. Mark it resumable: the manifest checkpoint lets the next run
            # continue where it stopped instead of starting over.
            for row in db.execute("SELECT id FROM projects WHERE index_status='indexing'").fetchall():
                if FileLock(self.data_dir / "locks" / f"index-{row['id']}.lock").is_locked_elsewhere():
                    continue  # another live process (e.g. the background service) is indexing it
                db.execute(
                    """UPDATE projects SET index_status='interrupted',
                       index_error='Indexing was interrupted; it will resume where it left off.'
                       WHERE id=?""",
                    (row["id"],),
                )

    @staticmethod
    def project_row(row):
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "path": row["path"],
            "indexStatus": row["index_status"],
            "indexed": row["indexed"],
            "skipped": row["skipped"],
            "removed": row["removed"],
            "indexError": row["index_error"],
            "progress": {
                "done": row["progress_done"],
                "total": row["progress_total"],
                "file": row["progress_file"],
                "startedAt": row["started_at"],
            },
        }

    def _with_mode(self, db, project):
        if project is not None:
            row = db.execute(
                "SELECT settings_json FROM project_settings WHERE project_id=?", (project["id"],)
            ).fetchone()
            try:
                stored = json.loads(row["settings_json"]) if row else {}
            except ValueError:
                stored = {}
            project["mode"] = normalize_mode(stored.get("mode"))
        return project

    def list_projects(self):
        with self.connect() as db:
            return [
                self._with_mode(db, self.project_row(row))
                for row in db.execute("SELECT * FROM projects ORDER BY name COLLATE NOCASE")
            ]

    def get_project(self, project_id):
        with self.connect() as db:
            return self._with_mode(
                db,
                self.project_row(
                    db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
                ),
            )

    def get_settings(self, project_id):
        """Stored per-project settings merged over the defaults (always a complete dict)."""
        with self.connect() as db:
            row = db.execute(
                "SELECT settings_json FROM project_settings WHERE project_id=?", (project_id,)
            ).fetchone()
        try:
            stored = json.loads(row["settings_json"]) if row else {}
        except ValueError:
            stored = {}
        merged = {**DEFAULT_SETTINGS, **{k: v for k, v in stored.items() if k in DEFAULT_SETTINGS}}
        merged["mode"] = normalize_mode(merged["mode"])
        return merged

    def put_settings(self, project_id, values):
        merged = {**self.get_settings(project_id), **values}
        with self.connect() as db:
            db.execute(
                """INSERT INTO project_settings(project_id, settings_json, updated_at) VALUES(?,?,?)
                   ON CONFLICT(project_id) DO UPDATE SET settings_json=excluded.settings_json,
                   updated_at=excluded.updated_at""",
                (project_id, json.dumps(merged), utc_now()),
            )
        return merged

    def add_project(self, project_id, name, path):
        with self.connect() as db:
            db.execute(
                """INSERT INTO projects(id,name,path,index_status,updated_at)
                   VALUES(?,?,?,'needs_indexing',?)""",
                (project_id, name, path, utc_now()),
            )
        return self.get_project(project_id)

    def set_index_state(self, project_id, status, *, stats=None, error=None):
        stats = stats or {}
        with self.connect() as db:
            db.execute(
                """UPDATE projects
                   SET index_status=?, indexed=?, skipped=?, removed=?, index_error=?, updated_at=?
                   WHERE id=?""",
                (
                    status,
                    stats.get("indexed", 0),
                    stats.get("skipped", 0),
                    stats.get("removed", 0),
                    error,
                    utc_now(),
                    project_id,
                ),
            )

    def try_start_indexing(self, project_id):
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE projects SET index_status='indexing', index_error=NULL,
                   indexed=0, skipped=0, removed=0, progress_done=0, progress_total=0,
                   progress_file=NULL, started_at=?, updated_at=?
                   WHERE id=? AND index_status<>'indexing'""",
                (utc_now(), utc_now(), project_id),
            )
            return cursor.rowcount == 1

    def set_progress(self, project_id, done, total, current=None, stats=None):
        stats = stats or {}
        with self.connect() as db:
            db.execute(
                """UPDATE projects SET progress_done=?, progress_total=?, progress_file=?,
                   indexed=?, skipped=?, updated_at=? WHERE id=? AND index_status='indexing'""",
                (done, total, current, stats.get("indexed", 0), stats.get("skipped", 0), utc_now(), project_id),
            )

    def set_progress_final(self, project_id, total):
        with self.connect() as db:
            db.execute(
                "UPDATE projects SET progress_done=?, progress_total=?, progress_file=NULL WHERE id=?",
                (total, total, project_id),
            )

    def indexing_heartbeats(self):
        """{project_id: last time its indexing started or reported progress} for running jobs."""
        with self.connect() as db:
            return {
                r["id"]: r["updated_at"]
                for r in db.execute("SELECT id, updated_at FROM projects WHERE index_status='indexing'")
            }

    def fail_indexing(self, project_id, error):
        """Move a project off 'indexing' to 'failed'. No-op if it already finished."""
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE projects SET index_status='failed', index_error=?, progress_file=NULL, updated_at=?
                   WHERE id=? AND index_status='indexing'""",
                (error, utc_now(), project_id),
            )
            return cursor.rowcount == 1

    def interrupted_project_ids(self):
        with self.connect() as db:
            return [r["id"] for r in db.execute("SELECT id FROM projects WHERE index_status='interrupted'")]

    def add_chat(self, chat_id, project_id, title):
        now = utc_now()
        with self.connect() as db:
            db.execute(
                "INSERT INTO chats(id,project_id,title,created_at,updated_at) VALUES(?,?,?,?,?)",
                (chat_id, project_id, title, now, now),
            )
        return self.get_chat(project_id, chat_id)

    def get_chat(self, project_id, chat_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM chats WHERE project_id=? AND id=?",
                (project_id, chat_id),
            ).fetchone()
            return dict(row) if row else None

    def title_chat_if_default(self, chat_id, title):
        with self.connect() as db:
            db.execute(
                """UPDATE chats SET title=?, updated_at=?
                   WHERE id=? AND title='New chat'""",
                (title, utc_now(), chat_id),
            )

    def list_chats(self, project_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM chats WHERE project_id=? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def add_message(self, message_id, chat_id, role, content, sources=None):
        with self.connect() as db:
            db.execute(
                """INSERT INTO messages(id,chat_id,role,content,sources_json,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (
                    message_id,
                    chat_id,
                    role,
                    content,
                    json.dumps(sources or []),
                    utc_now(),
                ),
            )
            db.execute("UPDATE chats SET updated_at=? WHERE id=?", (utc_now(), chat_id))

    def list_messages(self, chat_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM messages WHERE chat_id=? ORDER BY created_at,id",
                (chat_id,),
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "role": row["role"],
                    "content": row["content"],
                    "sources": json.loads(row["sources_json"]),
                    "createdAt": row["created_at"],
                }
                for row in rows
            ]
