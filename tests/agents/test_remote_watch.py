import subprocess

import pytest
from fastapi.testclient import TestClient

from coworker import gitsync, integrations, mailer, scheduler
from coworker.api.app import create_app
from coworker.storage import ops
from coworker.storage.sqlite import Store


def git(cwd, *args):
    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True,
    )


def push_new_commit(seed, name="b.py"):
    (seed / name).write_text("y = 2\n")
    git(seed, "add", ".")
    git(seed, "commit", "-m", f"add {name}")
    git(seed, "push", "origin", "HEAD:main")


@pytest.fixture
def remote_and_clone(tmp_path):
    remote, seed, clone = tmp_path / "remote.git", tmp_path / "seed", tmp_path / "clone"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(remote), str(seed)], check=True, capture_output=True)
    (seed / "a.py").write_text("x = 1\n")
    git(seed, "add", ".")
    git(seed, "commit", "-m", "first")
    git(seed, "push", "origin", "HEAD:main")
    subprocess.run(["git", "clone", str(remote), str(clone)], check=True, capture_output=True)
    return seed, clone


@pytest.fixture
def client_and_project(tmp_path, remote_and_clone):
    seed, clone = remote_and_clone
    store = Store(tmp_path / "data")
    app = create_app(store=store, data_dir=tmp_path / "data", run_scheduler=False)
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "Clone", "path": str(clone)}).json()["project"]
    return client, app, store, project, seed, clone


def test_parse_remote_handles_providers_and_never_leaks_credentials():
    gh = gitsync.parse_remote("https://ghp_SECRET@github.com/acme/widgets.git")
    assert gh == {"provider": "github", "host": "github.com", "owner": "acme", "repo": "widgets",
                  "webUrl": "https://github.com/acme/widgets"}
    assert "SECRET" not in str(gh)
    assert gitsync.parse_remote("git@github.com:acme/widgets.git")["repo"] == "widgets"
    assert gitsync.parse_remote("git@gitlab.example.com:grp/sub/proj.git")["owner"] == "grp/sub"
    assert gitsync.parse_remote("https://bitbucket.org/t/r")["provider"] == "bitbucket"
    assert gitsync.parse_remote("https://dev.azure.com/org/proj/_git/r")["provider"] == "azure"
    assert gitsync.parse_remote("C:/local/path") is None


def test_check_updates_detects_new_commits_without_pulling(remote_and_clone):
    seed, clone = remote_and_clone
    assert gitsync.check_updates(clone)["status"] == "current"
    push_new_commit(seed)
    found = gitsync.check_updates(clone)
    assert found["status"] == "updates" and found["behind"] == 1 and "add b.py" in found["incoming"][0]
    assert not (clone / "b.py").exists()  # detection is read-only


def test_watch_job_notifies_once_per_new_upstream_head(client_and_project, monkeypatch):
    client, app, store, project, seed, clone = client_and_project
    mails = []
    monkeypatch.setattr(mailer, "send_report", lambda s, subj, html, name: mails.append(subj) or "sent")
    client.put("/api/settings", json={"admin_email": "admin@example.com", "smtp_host": "mail.test"})
    job = client.post(
        "/api/jobs", json={"projectId": project["id"], "kind": "watch", "schedule": "every 30m"}
    ).json()["job"]
    run = app.state.scheduler.run_job

    run(job["id"])
    assert client.get("/api/dashboard").json()["jobs"][0]["lastDetail"].startswith("Up to date")
    push_new_commit(seed)
    run(job["id"])
    run(job["id"])  # same head again: no second email
    saved = client.get("/api/dashboard").json()["jobs"][0]
    assert saved["lastStatus"] == "updates" and "already notified" in saved["lastDetail"]
    assert len(mails) == 1 and "1 new commit" in mails[0]
    push_new_commit(seed, "c.py")
    run(job["id"])
    assert len(mails) == 2
    assert not (clone / "b.py").exists()


def test_check_endpoint_reports_remote_and_updates(client_and_project, monkeypatch):
    client, app, store, project, seed, clone = client_and_project
    monkeypatch.setattr(integrations, "summary", lambda remote, force=False: {"provider": "git", "api": False})
    push_new_commit(seed)
    body = client.post(f"/api/repos/{project['id']}/check").json()
    assert body["updates"]["behind"] == 1 and body["hosting"] == {"provider": "git", "api": False}
    assert client.post("/api/repos/nope/check").status_code == 404
    assert client.get("/api/dashboard/remote").json()["remotes"][project["id"]]["hosting"]["api"] is False


def test_github_summary_collects_prs_ci_and_caches(monkeypatch):
    calls = []

    def fake_get(url, headers):
        calls.append(url)
        if url.endswith("/widgets"):
            return {"default_branch": "main", "pushed_at": "2026-01-01T00:00:00Z", "private": False,
                    "open_issues_count": 5}
        if "/pulls" in url:
            return [{}, {}]
        if "/commits/" in url:
            return {"sha": "abcdef123", "commit": {"message": "Fix bug\n\nlong", "author": {"date": "2026-01-01"}}}
        return {"workflow_runs": [{"name": "CI", "status": "completed", "conclusion": "success"}]}

    monkeypatch.setattr(integrations, "_get", fake_get)
    monkeypatch.setattr(integrations, "_cache", {})
    remote = gitsync.parse_remote("https://github.com/acme/widgets.git")
    data = integrations.summary(remote)
    assert data["openPrs"] == 2 and data["openIssues"] == 3
    assert data["latestCommit"] == {"sha": "abcdef1", "message": "Fix bug", "date": "2026-01-01"}
    assert data["ci"]["conclusion"] == "success"
    n = len(calls)
    integrations.summary(remote)
    assert len(calls) == n  # cached
    other = integrations.summary(gitsync.parse_remote("https://bitbucket.org/t/r"))
    assert other == {"provider": "bitbucket", "api": False}


def test_github_errors_degrade_instead_of_raising(monkeypatch):
    def boom(url, headers):
        raise integrations.ApiError("not found, private, or rate-limited - set a token to see more")

    monkeypatch.setattr(integrations, "_get", boom)
    monkeypatch.setattr(integrations, "_cache", {})
    data = integrations.summary(gitsync.parse_remote("https://github.com/acme/private"))
    assert data["api"] is True and "token" in data["error"]


def test_minute_schedules_and_bounds():
    scheduler.parse_schedule("every 30m")
    for bad in ("every 4m", "every 1441m", "every m"):
        with pytest.raises(ValueError):
            scheduler.parse_schedule(bad)


def test_only_one_process_leads_the_schedule(tmp_path):
    store = Store(tmp_path / "data")
    ops.ensure_tables(store)
    first = scheduler.Scheduler(store, tmp_path / "data")
    second = scheduler.Scheduler(store, tmp_path / "data")
    try:
        assert first.start() is True
        assert second.start() is False  # app stays passive while the service leads
        assert first.mode() == "running" and second.mode() == "background-service"
    finally:
        first.shutdown()
    assert second.mode() == "stopped"


def test_leader_picks_up_jobs_added_by_another_process(tmp_path, remote_and_clone):
    _, clone = remote_and_clone
    store = Store(tmp_path / "data")
    ops.ensure_tables(store)
    store.add_project("p1", "Clone", str(clone))
    lead = scheduler.Scheduler(store, tmp_path / "data")
    try:
        lead.start()
        job = ops.add_job(store, "p1", "sync", "every 1h")  # written by the passive API process
        lead.reconcile()  # what the 20s poll does
        assert lead.scheduler.get_job(job["id"]) is not None
        ops.update_job(store, job["id"], enabled=False)
        lead.reconcile()
        assert lead.scheduler.get_job(job["id"]) is None
    finally:
        lead.shutdown()


def test_old_jobs_table_without_watch_kind_is_migrated(tmp_path):
    store = Store(tmp_path / "data")
    with store.connect() as db:
        db.executescript(
            """CREATE TABLE jobs (id TEXT PRIMARY KEY,
               project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
               kind TEXT NOT NULL CHECK(kind IN ('sync','report','audit')), schedule TEXT NOT NULL,
               enabled INTEGER NOT NULL DEFAULT 1, email INTEGER NOT NULL DEFAULT 1,
               last_run_at TEXT, last_status TEXT, last_detail TEXT, created_at TEXT NOT NULL);"""
        )
        db.execute("INSERT INTO projects(id,name,path,updated_at) VALUES('p1','n','/x','t')")
        db.execute("INSERT INTO jobs(id,project_id,kind,schedule,created_at) VALUES('j1','p1','report','daily 09:00','t')")
    ops.ensure_tables(store)
    assert [j["id"] for j in ops.list_jobs(store)] == ["j1"]  # data survived
    assert ops.add_job(store, "p1", "watch", "every 30m")["kind"] == "watch"
