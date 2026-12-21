"""Work sessions (Teach mode), their redacted events, and the consent log."""

import json
import uuid
from datetime import UTC, datetime

from ..storage.sqlite import utc_now
from . import flags
from .redact import redact_payload, redact_text

# A recording with no activity for this long is closed for review (scenario: forgot to press Stop).
IDLE_LIMIT_SECONDS = 120 * 60
MAX_EVENTS_PER_SESSION = 2000
ACTIVE = ("recording", "paused")


class ActivityError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def ensure_tables(store):
    with store.connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS activity_sessions (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL CHECK(status IN ('recording','paused','review','saved')),
                project_id TEXT,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                paused_at TEXT,
                paused_seconds REAL NOT NULL DEFAULT 0,
                last_activity_at TEXT NOT NULL,
                auto_stopped INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS activity_events (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES activity_sessions(id) ON DELETE CASCADE,
                ts TEXT NOT NULL,
                source TEXT NOT NULL,
                kind TEXT NOT NULL,
                project_id TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS activity_events_session ON activity_events(session_id, ts);
            CREATE TABLE IF NOT EXISTS consent_log (
                id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT ''
            );
            """
        )


def _now():
    return datetime.now(UTC)


def _parse(value):
    return datetime.fromisoformat(value) if value else None


def log_consent(store, action, detail=""):
    with store.connect() as db:
        db.execute(
            "INSERT INTO consent_log(id, ts, action, detail) VALUES (?,?,?,?)",
            (str(uuid.uuid4()), utc_now(), action, redact_text(detail, 200)),
        )


def list_consent(store, limit=50):
    with store.connect() as db:
        rows = db.execute("SELECT * FROM consent_log ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "ts": r["ts"], "action": r["action"], "detail": r["detail"]} for r in rows]


def _active_seconds(row, end=None):
    start = _parse(row["started_at"])
    stop = _parse(row["ended_at"]) or end or _now()
    paused = row["paused_seconds"]
    if row["status"] == "paused" and row["paused_at"]:
        paused += (stop - _parse(row["paused_at"])).total_seconds()
    return max(0, int((stop - start).total_seconds() - paused))


def _view(row, event_count):
    return {
        "id": row["id"],
        "label": row["label"],
        "status": row["status"],
        "projectId": row["project_id"],
        "startedAt": row["started_at"],
        "endedAt": row["ended_at"],
        "durationSeconds": _active_seconds(row),
        "eventCount": event_count,
        "autoStopped": bool(row["auto_stopped"]),
    }


def _counts(db):
    return {r["session_id"]: r["n"] for r in db.execute(
        "SELECT session_id, COUNT(*) AS n FROM activity_events GROUP BY session_id")}


def _close_if_idle(db):
    row = db.execute("SELECT * FROM activity_sessions WHERE status IN ('recording','paused')").fetchone()
    if row is None:
        return
    idle = (_now() - _parse(row["last_activity_at"])).total_seconds()
    if idle <= IDLE_LIMIT_SECONDS:
        return
    ended = row["last_activity_at"]
    paused = row["paused_seconds"]
    if row["status"] == "paused" and row["paused_at"]:
        paused += max(0, (_parse(ended) - _parse(row["paused_at"])).total_seconds())
    db.execute(
        """UPDATE activity_sessions SET status='review', ended_at=?, paused_at=NULL, paused_seconds=?,
           auto_stopped=1 WHERE id=?""",
        (ended, max(0, paused), row["id"]),
    )


def current(store):
    with store.connect() as db:
        _close_if_idle(db)
        row = db.execute(
            "SELECT * FROM activity_sessions WHERE status IN ('recording','paused','review') "
            "ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        n = db.execute("SELECT COUNT(*) AS n FROM activity_events WHERE session_id=?", (row["id"],)).fetchone()["n"]
    return _view(row, n)


def _get(db, session_id):
    row = db.execute("SELECT * FROM activity_sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        raise ActivityError("Session was not found.", 404)
    return row


def _event_count(db, session_id):
    return db.execute("SELECT COUNT(*) AS n FROM activity_events WHERE session_id=?", (session_id,)).fetchone()["n"]


def start(store, label="", project_id=None):
    if not flags.is_enabled(store, "learning.teach_mode"):
        raise ActivityError("Teach mode is turned off in settings.", 403)
    with store.connect() as db:
        _close_if_idle(db)
        busy = db.execute("SELECT status FROM activity_sessions WHERE status IN ('recording','paused','review')").fetchone()
        if busy is not None:
            raise ActivityError(
                "Finish the current session first." if busy["status"] != "review"
                else "Save or discard the session waiting for review first."
            )
        now = utc_now()
        session_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO activity_sessions(id,label,status,project_id,started_at,last_activity_at) "
            "VALUES (?,?,?,?,?,?)",
            (session_id, redact_text(label, 120), "recording", project_id, now, now),
        )
        row = _get(db, session_id)
    log_consent(store, "session_started", label)
    return _view(row, 0)


def pause(store, session_id):
    with store.connect() as db:
        row = _get(db, session_id)
        if row["status"] != "recording":
            raise ActivityError("Only a recording session can be paused.")
        db.execute("UPDATE activity_sessions SET status='paused', paused_at=? WHERE id=?", (utc_now(), session_id))
        row = _get(db, session_id)
        return _view(row, _event_count(db, session_id))


def resume(store, session_id):
    with store.connect() as db:
        row = _get(db, session_id)
        if row["status"] != "paused":
            raise ActivityError("Only a paused session can be resumed.")
        extra = (_now() - _parse(row["paused_at"])).total_seconds()
        db.execute(
            "UPDATE activity_sessions SET status='recording', paused_at=NULL, paused_seconds=paused_seconds+?, "
            "last_activity_at=? WHERE id=?",
            (extra, utc_now(), session_id),
        )
        row = _get(db, session_id)
        return _view(row, _event_count(db, session_id))


def stop(store, session_id):
    with store.connect() as db:
        row = _get(db, session_id)
        if row["status"] not in ACTIVE:
            raise ActivityError("This session is not recording.")
        paused = row["paused_seconds"]
        now = _now()
        if row["status"] == "paused" and row["paused_at"]:
            paused += (now - _parse(row["paused_at"])).total_seconds()
        db.execute(
            "UPDATE activity_sessions SET status='review', ended_at=?, paused_at=NULL, paused_seconds=? WHERE id=?",
            (now.isoformat(), paused, session_id),
        )
        row = _get(db, session_id)
        return _view(row, _event_count(db, session_id))


def save(store, session_id, label=None):
    with store.connect() as db:
        row = _get(db, session_id)
        if row["status"] != "review":
            raise ActivityError("Stop the session before saving it.")
        name = redact_text(label, 120) if label is not None else row["label"]
        db.execute("UPDATE activity_sessions SET status='saved', label=? WHERE id=?", (name, session_id))
        row = _get(db, session_id)
        view = _view(row, _event_count(db, session_id))
    log_consent(store, "session_saved", name)
    return view


def delete(store, session_id):
    with store.connect() as db:
        _get(db, session_id)
        db.execute("DELETE FROM activity_sessions WHERE id=?", (session_id,))
    log_consent(store, "session_deleted", session_id)


def forget_all(store):
    with store.connect() as db:
        count = db.execute("SELECT COUNT(*) AS n FROM activity_sessions").fetchone()["n"]
        db.execute("DELETE FROM activity_sessions")
    log_consent(store, "forget_all", f"{count} sessions")
    return count


def list_sessions(store, limit=100):
    with store.connect() as db:
        _close_if_idle(db)
        counts = _counts(db)
        rows = db.execute(
            "SELECT * FROM activity_sessions WHERE status IN ('saved','review') ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_view(r, counts.get(r["id"], 0)) for r in rows]


def get_session(store, session_id):
    with store.connect() as db:
        row = _get(db, session_id)
        events = db.execute(
            "SELECT * FROM activity_events WHERE session_id=? ORDER BY ts", (session_id,)
        ).fetchall()
    view = _view(row, len(events))
    view["events"] = [
        {"id": e["id"], "ts": e["ts"], "source": e["source"], "kind": e["kind"],
         "projectId": e["project_id"], "payload": json.loads(e["payload_json"])}
        for e in events
    ]
    return view


def delete_event(store, session_id, event_id):
    with store.connect() as db:
        _get(db, session_id)
        db.execute("DELETE FROM activity_events WHERE id=? AND session_id=?", (event_id, session_id))


def touch(store):
    """Mark the recording session as active now (the user is at the keyboard)."""
    try:
        with store.connect() as db:
            db.execute("UPDATE activity_sessions SET last_activity_at=? WHERE status='recording'", (utc_now(),))
    except Exception:  # noqa: BLE001 - best effort
        pass


def record_event(store, source, kind, payload=None, project_id=None):
    """Attach an event to the recording session, if there is one. Never raises into callers:
    learning must not be able to break a chat or a terminal run."""
    try:
        with store.connect() as db:
            row = db.execute("SELECT * FROM activity_sessions WHERE status='recording'").fetchone()
            if row is None:
                return False
            if _event_count(db, row["id"]) >= MAX_EVENTS_PER_SESSION:
                return False
            now = utc_now()
            db.execute(
                "INSERT INTO activity_events(id,session_id,ts,source,kind,project_id,payload_json) VALUES (?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), row["id"], now, source[:40], kind[:40], project_id,
                 json.dumps(redact_payload(payload or {}))),
            )
            db.execute("UPDATE activity_sessions SET last_activity_at=? WHERE id=?", (now, row["id"]))
        return True
    except Exception:  # noqa: BLE001 - see docstring
        return False
