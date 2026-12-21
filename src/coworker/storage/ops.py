"""SQLite tables for the dashboard: scheduled jobs, generated reports, admin settings."""

import uuid

from .sqlite import utc_now

KINDS = ("sync", "report", "audit", "watch")
SETTING_KEYS = ("admin_email", "smtp_host", "smtp_port", "smtp_user", "smtp_from", "smtp_starttls")


def ensure_tables(store):
    with store.connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('sync','report','audit','watch')),
                schedule TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                email INTEGER NOT NULL DEFAULT 1,
                last_run_at TEXT,
                last_status TEXT,
                last_detail TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                created_at TEXT NOT NULL,
                path TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                email_status TEXT NOT NULL DEFAULT 'not_sent'
            );
            CREATE INDEX IF NOT EXISTS reports_project_created ON reports(project_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
        )
        _migrate_job_kinds(db)


def _migrate_job_kinds(db):
    """Older databases have a CHECK that predates the 'watch' kind; rebuild the table once."""
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
    if row is None or "'watch'" in row["sql"]:
        return
    db.executescript(
        """
        ALTER TABLE jobs RENAME TO jobs_old;
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('sync','report','audit','watch')),
            schedule TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            email INTEGER NOT NULL DEFAULT 1,
            last_run_at TEXT,
            last_status TEXT,
            last_detail TEXT,
            created_at TEXT NOT NULL
        );
        INSERT INTO jobs SELECT id,project_id,kind,schedule,enabled,email,last_run_at,last_status,last_detail,created_at FROM jobs_old;
        DROP TABLE jobs_old;
        """
    )


def get_state(store, key, default=None):
    with store.connect() as db:
        row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def put_state(store, key, value):
    with store.connect() as db:
        db.execute(
            "INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def _job(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "projectId": row["project_id"],
        "kind": row["kind"],
        "schedule": row["schedule"],
        "enabled": bool(row["enabled"]),
        "email": bool(row["email"]),
        "lastRunAt": row["last_run_at"],
        "lastStatus": row["last_status"],
        "lastDetail": row["last_detail"],
    }


def _report(row):
    return {
        "id": row["id"],
        "projectId": row["project_id"],
        "kind": row["kind"],
        "createdAt": row["created_at"],
        "summary": row["summary"],
        "emailStatus": row["email_status"],
    }


def list_jobs(store):
    with store.connect() as db:
        return [_job(r) for r in db.execute("SELECT * FROM jobs ORDER BY created_at")]


def get_job(store, job_id):
    with store.connect() as db:
        return _job(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def add_job(store, project_id, kind, schedule, email=True):
    job_id = str(uuid.uuid4())
    with store.connect() as db:
        db.execute(
            "INSERT INTO jobs(id,project_id,kind,schedule,email,created_at) VALUES(?,?,?,?,?,?)",
            (job_id, project_id, kind, schedule, int(email), utc_now()),
        )
    return get_job(store, job_id)


def update_job(store, job_id, *, enabled=None, schedule=None, email=None):
    fields, values = [], []
    for column, value in (("enabled", enabled), ("schedule", schedule), ("email", email)):
        if value is not None:
            fields.append(f"{column}=?")
            values.append(int(value) if isinstance(value, bool) else value)
    if fields:
        with store.connect() as db:
            db.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id=?", (*values, job_id))
    return get_job(store, job_id)


def delete_job(store, job_id):
    with store.connect() as db:
        return db.execute("DELETE FROM jobs WHERE id=?", (job_id,)).rowcount == 1


def record_run(store, job_id, status, detail):
    with store.connect() as db:
        db.execute(
            "UPDATE jobs SET last_run_at=?, last_status=?, last_detail=? WHERE id=?",
            (utc_now(), status, detail[:500], job_id),
        )


def add_report(store, project_id, kind, path, summary, email_status="not_sent"):
    report_id = str(uuid.uuid4())
    with store.connect() as db:
        db.execute(
            "INSERT INTO reports(id,project_id,kind,created_at,path,summary,email_status) VALUES(?,?,?,?,?,?,?)",
            (report_id, project_id, kind, utc_now(), str(path), summary, email_status),
        )
    return report_id


def set_report_email(store, report_id, status):
    with store.connect() as db:
        db.execute("UPDATE reports SET email_status=? WHERE id=?", (status[:300], report_id))


def list_reports(store, limit=30):
    with store.connect() as db:
        return [
            _report(r)
            for r in db.execute("SELECT * FROM reports ORDER BY created_at DESC LIMIT ?", (limit,))
        ]


def report_path(store, report_id):
    with store.connect() as db:
        row = db.execute("SELECT path FROM reports WHERE id=?", (report_id,)).fetchone()
        return row["path"] if row else None


def get_settings(store):
    with store.connect() as db:
        return {r["key"]: r["value"] for r in db.execute("SELECT key,value FROM settings")}


def put_settings(store, values):
    with store.connect() as db:
        for key, value in values.items():
            if key in SETTING_KEYS and value is not None:
                db.execute(
                    "INSERT INTO settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, str(value).strip()),
                )
    return get_settings(store)
