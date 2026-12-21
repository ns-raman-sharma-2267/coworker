from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from coworker.activity import flags, redact
from coworker.activity import store as sessions
from coworker.api.app import create_app
from coworker.storage import ops
from coworker.storage.sqlite import Store


@pytest.fixture
def client(tmp_path):
    app = create_app(store=Store(tmp_path), run_scheduler=False)
    with TestClient(app) as c:
        yield c


# ---- redaction ------------------------------------------------------------------------

@pytest.mark.parametrize("secret", [
    "sk-abcdefghijklmnop1234", "ghp_abcdefghijklmnopqrstuvwx", "AKIAABCDEFGHIJKLMNOP",
    "Bearer abcdefgh12345678", "xoxb-1234567890-abcdef",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefgh",
])
def test_secrets_are_masked(secret):
    assert secret not in redact.redact_text(f"run with {secret} now")


def test_assignments_urls_emails_and_user_dirs_are_masked():
    out = redact.redact_text(
        r"password=hunter2 token: abc123 db postgres://bob:pw123@host/x mail raman@netsmartz.com C:\Users\raman.sharma\proj"
    )
    for leaked in ("hunter2", "abc123", "pw123", "raman@netsmartz.com", "raman.sharma"):
        assert leaked not in out
    assert r"C:\Users\<user>" in out


def test_sensitive_files_are_blocked_entirely():
    for path in (".env", r"D:\p\.env.local", "x/id_rsa", "a/secrets.json", "k/server.pem"):
        assert redact.redact_payload({"path": path, "note": "x"}) == {"blocked": True, "reason": "sensitive file"}
    assert redact.redact_payload({"path": "src/app.py"}) == {"path": "src/app.py"}


def test_long_text_is_truncated():
    assert len(redact.redact_text("a " * 1000)) <= redact.MAX_TEXT


# ---- flags ----------------------------------------------------------------------------

def test_flag_defaults_and_unavailable_flags_cannot_be_enabled(tmp_path):
    store = Store(tmp_path)
    ops.ensure_tables(store)
    values = flags.get_flags(store)
    assert values["learning.teach_mode"] is True
    assert values["learning.auto_observe"] is False and values["routines.auto_run"] is False
    # features that are not built yet report off, even if their default is "on"
    assert values["learning.suggestions"] is False and values["background.jobs"] is False
    with pytest.raises(flags.FlagError):
        flags.set_flags(store, {"routines.auto_run": True})
    with pytest.raises(flags.FlagError):
        flags.set_flags(store, {"nope": True})
    assert flags.set_flags(store, {"voice.tts": True}) == ["voice.tts"]
    assert flags.is_enabled(store, "voice.tts")


# ---- sessions -------------------------------------------------------------------------

def test_full_teach_flow_via_api(client):
    session = client.post("/api/activity/sessions/start", json={"label": "morning check"}).json()["session"]
    sid = session["id"]
    assert client.get("/api/activity/current").json()["session"]["status"] == "recording"
    assert client.post("/api/activity/sessions/start", json={}).status_code == 409  # one at a time

    client.post(f"/api/activity/sessions/{sid}/note", json={"text": "pulled latest, token=abc12345"})
    client.post(f"/api/activity/sessions/{sid}/pause")
    sessions.record_event(client.app.state.store, "coworker", "chat_message", {"text": "while paused"})
    client.post(f"/api/activity/sessions/{sid}/resume")
    stopped = client.post(f"/api/activity/sessions/{sid}/stop").json()["session"]
    assert stopped["status"] == "review" and stopped["eventCount"] == 1  # paused event not recorded

    assert client.post("/api/activity/sessions/start", json={}).status_code == 409  # review pending
    saved = client.post(f"/api/activity/sessions/{sid}/save", json={"label": "Morning check"}).json()["session"]
    assert saved["status"] == "saved" and saved["label"] == "Morning check"

    detail = client.get(f"/api/activity/sessions/{sid}").json()["session"]
    assert "abc12345" not in str(detail["events"])
    assert client.get("/api/activity/sessions").json()["sessions"][0]["id"] == sid
    assert client.get("/api/activity/current").json()["session"] is None

    assert client.delete(f"/api/activity/sessions/{sid}").status_code == 200
    assert client.get(f"/api/activity/sessions/{sid}").status_code == 404
    actions = [e["action"] for e in client.get("/api/activity/consent").json()["entries"]]
    assert {"session_started", "session_saved", "session_deleted"} <= set(actions)


def test_teach_mode_flag_blocks_start(client):
    client.put("/api/activity/flags", json={"flags": {"learning.teach_mode": False}})
    assert client.post("/api/activity/sessions/start", json={}).status_code == 403


def test_enabling_unavailable_flag_is_422(client):
    assert client.put("/api/activity/flags", json={"flags": {"routines.auto_run": True}}).status_code == 422


def test_events_only_recorded_while_recording(client):
    store = client.app.state.store
    assert sessions.record_event(store, "coworker", "chat_message", {"text": "x"}) is False
    client.post("/api/activity/sessions/start", json={})
    assert sessions.record_event(store, "coworker", "chat_message", {"text": "x"}) is True


def test_forget_all_requires_confirm(client):
    sid = client.post("/api/activity/sessions/start", json={}).json()["session"]["id"]
    client.post(f"/api/activity/sessions/{sid}/stop")
    assert client.delete("/api/activity/sessions").status_code == 400
    assert client.delete("/api/activity/sessions?confirm=true").json() == {"deleted": 1}
    assert client.get("/api/activity/current").json()["session"] is None


def test_idle_recording_is_closed_for_review(client):
    store = client.app.state.store
    sid = client.post("/api/activity/sessions/start", json={}).json()["session"]["id"]
    old = (datetime.now(UTC) - timedelta(seconds=sessions.IDLE_LIMIT_SECONDS + 600)).isoformat()
    with store.connect() as db:
        db.execute("UPDATE activity_sessions SET started_at=?, last_activity_at=? WHERE id=?", (old, old, sid))
    current = client.get("/api/activity/current").json()["session"]
    assert current["status"] == "review" and current["autoStopped"] is True
    assert current["endedAt"] == old


def test_record_event_never_raises_even_if_storage_fails():
    class Broken:
        def connect(self):
            raise RuntimeError("db down")

    assert sessions.record_event(Broken(), "x", "y", None) is False


# ---- collectors -----------------------------------------------------------------------

from coworker.activity import collectors


def test_app_categories_and_git_log_parsing():
    assert collectors.categorize_app("Code.exe") == "ide"
    assert collectors.categorize_app("chrome.exe") == "browser"
    assert collectors.categorize_app("WindowsTerminal.exe") == "terminal"
    assert collectors.categorize_app("mystery.exe") == "other"
    line = "a1 b2 Raman Sharma <raman@netsmartz.com> 1700000000 +0530\tcommit: fix login token=abc12345 bug"
    kind, action, detail = collectors.parse_git_log_line(line)
    assert kind == "git_commit" and "raman" not in detail.lower() and "abc12345" not in detail
    assert collectors.parse_git_log_line("a b c\tcheckout: moving from main to dev")[0] == "git_checkout"
    assert collectors.parse_git_log_line("no tab here") is None


def test_noise_and_excluded_folders_are_skipped():
    ex = collectors.DEFAULT_EXCLUDES
    assert collectors.relevant_path("src/app.py", ex)
    assert not collectors.relevant_path("node_modules/x/index.js", ex)
    assert not collectors.relevant_path("src/__pycache__/a.pyc", ex)
    assert not collectors.relevant_path("src/a.py.swp", ex)


@pytest.fixture
def svc(tmp_path):
    store = Store(tmp_path / "db")
    ops.ensure_tables(store)
    sessions.ensure_tables(store)
    project = tmp_path / "proj"
    project.mkdir()
    store.add_project("p1", "proj", str(project))
    service = collectors.CollectorService(
        store, window_probe=lambda: probe["value"], observer_factory=lambda: type(
            "Obs", (), {"start": lambda s: None, "stop": lambda s: None, "join": lambda s, timeout=None: None})(),
    )
    probe = {"value": None}
    service.probe = probe
    return store, service, project


def _events(store):
    session = sessions.current(store)
    return sessions.get_session(store, session["id"])["events"]


def test_file_and_git_events_become_steps_with_debounce(svc):
    store, service, project = svc
    sessions.start(store, "work")
    service.tick()  # begins watching
    (project / ".git" / "logs").mkdir(parents=True)
    (project / ".git" / "logs" / "HEAD").write_text("a b Me <m@x.io> 1 +0000\tcommit: ship it\n")
    target = str(project / "src" / "app.py")
    service.handle_fs_event("modified", target)
    service.handle_fs_event("modified", target)  # debounced duplicate
    service.handle_fs_event("modified", str(project / ".env"))  # sensitive
    service.handle_fs_event("modified", str(project / "node_modules" / "a.js"))  # excluded
    service.handle_fs_event("modified", str(project / ".git" / "logs" / "HEAD"))
    kinds = [(e["kind"], e["payload"]) for e in _events(store)]
    assert [k for k, _ in kinds] == ["file_changed", "file_changed", "git_commit"]
    assert kinds[0][1]["path"] == "src/app.py"
    assert kinds[1][1] == {"blocked": True, "reason": "sensitive file"}
    assert kinds[2][1]["detail"] == "ship it"


def test_app_switch_idle_and_heartbeat(svc):
    store, service, project = svc
    sessions.start(store)
    service.probe["value"] = {"app": "Code", "category": "ide", "idle": 3}
    service.tick()
    service.tick()  # same app: no duplicate
    service.probe["value"] = {"app": "chrome", "category": "browser", "idle": 3}
    service.tick()
    service.probe["value"] = {"app": "chrome", "category": "browser", "idle": 600}
    service.tick()
    service.probe["value"] = {"app": "chrome", "category": "browser", "idle": 2}
    service.tick()
    assert [e["kind"] for e in _events(store)] == ["app_switch", "app_switch", "went_idle", "back_from_idle"]


def test_window_tracking_flag_off_records_nothing(svc):
    store, service, project = svc
    flags.set_flags(store, {"learning.window_tracking": False})
    sessions.start(store)
    service.probe["value"] = {"app": "Code", "category": "ide", "idle": 1}
    service.tick()
    assert _events(store) == []


def test_ui_event_endpoint_records_only_while_recording(client):
    assert client.post("/api/activity/events", json={"kind": "project_opened", "name": "proj"}).json() == {"recorded": False}
    client.post("/api/activity/sessions/start", json={})
    assert client.post("/api/activity/events", json={"kind": "project_opened", "name": "proj"}).json() == {"recorded": True}
    assert client.post("/api/activity/events", json={"kind": "evil"}).status_code == 422


# ---- replay ---------------------------------------------------------------------------

def test_replay_plan_marks_what_can_and_cannot_be_repeated(client, tmp_path):
    store = client.app.state.store
    root = tmp_path / "proj"
    root.mkdir()
    store.add_project("p1", "proj", str(root))
    store.put_settings("p1", {"mode": "trusted", "allowedCommands": ["echo hi"]})

    sid = client.post("/api/activity/sessions/start", json={}).json()["session"]["id"]
    clean = "echo hi"
    secret = "deploy token=abc12345"
    for command in (clean, secret, "rm -rf /"):
        sessions.record_event(store, "coworker", "terminal_command",
                              {"command": command, "replayable": redact.is_clean(command)}, "p1")
    sessions.record_event(store, "coworker", "chat_message", {"text": "what changed?", "replayable": True}, "p1")
    sessions.record_event(store, "files", "file_changed", {"path": "a.py", "change": "modified"}, "p1")
    sessions.record_event(store, "coworker", "terminal_command", {"command": "echo old"}, "p1")  # pre-replay event
    sessions.record_event(store, "coworker", "terminal_command", {"command": "echo gone", "replayable": True}, "deleted")
    client.post(f"/api/activity/sessions/{sid}/note", json={"text": "check the dashboard"})
    assert client.get(f"/api/activity/sessions/{sid}/replay-plan").status_code == 409  # still recording
    client.post(f"/api/activity/sessions/{sid}/stop")

    plan = client.get(f"/api/activity/sessions/{sid}/replay-plan").json()["plan"]
    by_text = {s["text"]: s for s in plan["steps"]}
    assert by_text["echo hi"]["kind"] == "command" and by_text["echo hi"]["verdict"] == "allow"
    skipped_secret = [s for s in plan["steps"] if "deploy" in s["text"]][0]
    assert skipped_secret["kind"] == "skip" and "masked" in skipped_secret["reason"]
    assert by_text["rm -rf /"]["verdict"] == "deny"
    assert by_text["what changed?"]["kind"] == "ask"
    assert by_text["modified a.py"]["kind"] == "skip"
    assert by_text["echo old"]["kind"] == "skip" and "before replay" in by_text["echo old"]["reason"]
    assert by_text["echo gone"]["kind"] == "skip" and "no longer registered" in by_text["echo gone"]["reason"]
    assert by_text["check the dashboard"]["kind"] == "note"
    assert plan["runnable"] == 2  # echo hi + the question; the denied command is not runnable


def test_replay_can_be_switched_off_and_logged(client):
    sid = client.post("/api/activity/sessions/start", json={}).json()["session"]["id"]
    client.post(f"/api/activity/sessions/{sid}/stop")
    assert client.post(f"/api/activity/sessions/{sid}/replay-log", json={"ran": 2, "failed": 1, "skipped": 3}).status_code == 200
    entries = client.get("/api/activity/consent").json()["entries"]
    assert any(e["action"] == "replay_run" and "2 ran, 1 failed, 3 skipped" in e["detail"] for e in entries)
    client.put("/api/activity/flags", json={"flags": {"routines.run_on_command": False}})
    assert client.get(f"/api/activity/sessions/{sid}/replay-plan").status_code == 403


def test_trailing_whitespace_does_not_make_a_command_unreplayable(client, tmp_path):
    store = client.app.state.store
    root = tmp_path / "proj"
    root.mkdir()
    store.add_project("p1", "proj", str(root))
    store.put_settings("p1", {"mode": "trusted", "allowedCommands": ["echo hi"]})
    sid = client.post("/api/activity/sessions/start", json={}).json()["session"]["id"]
    run = client.post("/api/projects/p1/terminal/run", json={"command": "echo hi  "})
    assert run.status_code == 200, run.text
    client.post(f"/api/activity/sessions/{sid}/stop")
    steps = client.get(f"/api/activity/sessions/{sid}/replay-plan").json()["plan"]["steps"]
    assert [s["kind"] for s in steps] == ["command"] and steps[0]["text"] == "echo hi"
