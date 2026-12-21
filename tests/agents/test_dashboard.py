import subprocess

import pytest
from fastapi.testclient import TestClient

from coworker import gitsync, mailer, scheduler
from coworker.api.app import create_app
from coworker.storage import ops
from coworker.storage.sqlite import Store


def git(cwd, *args):
    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True,
    )


@pytest.fixture
def remote_and_clone(tmp_path):
    remote, seed, clone = tmp_path / "remote.git", tmp_path / "seed", tmp_path / "clone"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(remote), str(seed)], check=True, capture_output=True)
    (seed / "a.py").write_text("x = 1\n")
    git(seed, "add", "."); git(seed, "commit", "-m", "first"); git(seed, "push", "origin", "HEAD:main")
    subprocess.run(["git", "clone", str(remote), str(clone)], check=True, capture_output=True)
    return seed, clone


def push_new_commit(seed, name="b.py"):
    (seed / name).write_text("y = 2\n")
    git(seed, "add", "."); git(seed, "commit", "-m", f"add {name}"); git(seed, "push", "origin", "HEAD:main")


def test_sync_pulls_new_commits_then_reports_up_to_date(remote_and_clone):
    seed, clone = remote_and_clone
    assert gitsync.sync(clone)["status"] == "up-to-date"
    push_new_commit(seed)
    result = gitsync.sync(clone)
    assert result["status"] == "updated" and "add b.py" in result["commits"][0]
    assert (clone / "b.py").exists()
    assert gitsync.info(clone)["behind"] == 0


def test_sync_never_pulls_into_a_dirty_tree(remote_and_clone):
    seed, clone = remote_and_clone
    (clone / "a.py").write_text("x = 'local edit'\n")
    push_new_commit(seed)
    result = gitsync.sync(clone)
    assert result["status"] == "skipped"
    assert not (clone / "b.py").exists()
    assert (clone / "a.py").read_text() == "x = 'local edit'\n"


def test_sync_skips_non_repos(tmp_path):
    assert gitsync.sync(tmp_path)["status"] == "skipped"
    assert gitsync.info(tmp_path) == {"isRepo": False}


def test_schedule_parsing():
    scheduler.parse_schedule("daily 09:30")
    scheduler.parse_schedule("every 6h")
    for bad in ("daily 25:00", "every 0h", "every 999h", "hourly", ""):
        with pytest.raises(ValueError):
            scheduler.parse_schedule(bad)


def test_mailer_needs_config_and_uses_env_password(monkeypatch):
    assert mailer.send_report({}, "s", "<p>x</p>", "r.html") == "not_configured"
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): sent["addr"] = (host, port)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): pass
        def starttls(self): sent["tls"] = True
        def login(self, user, password): sent["login"] = (user, password)
        def send_message(self, message): sent["to"], sent["subject"] = message["To"], message["Subject"]

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("COWORKER_SMTP_PASSWORD", "s3cret")
    settings = {"admin_email": "admin@example.com", "smtp_host": "mail.test", "smtp_user": "bot"}
    assert mailer.send_report(settings, "Subj", "<p>x</p>", "r.html") == "sent"
    assert sent["addr"] == ("mail.test", 587) and sent["tls"] and sent["login"] == ("bot", "s3cret")
    assert sent["to"] == "admin@example.com"


@pytest.fixture
def client_and_project(tmp_path, remote_and_clone, monkeypatch):
    seed, clone = remote_and_clone
    store = Store(tmp_path / "data")
    app = create_app(store=store, data_dir=tmp_path / "data", run_scheduler=False)
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "Clone", "path": str(clone)}).json()["project"]
    return client, app, store, project, seed, clone


def test_job_run_syncs_reports_and_emails_admin(client_and_project, monkeypatch):
    client, app, store, project, seed, clone = client_and_project
    monkeypatch.setattr(mailer, "send_report", lambda s, subj, html, name: "sent")
    app.state.scheduler.audit_fn = lambda p: "## Audit\nNo verified issues."
    reindexed = []
    app.state.scheduler.reindex = reindexed.append
    client.put("/api/settings", json={"admin_email": "admin@example.com", "smtp_host": "mail.test"})
    job = client.post("/api/jobs", json={"projectId": project["id"], "kind": "audit", "schedule": "daily 09:00"}).json()["job"]
    push_new_commit(seed)

    app.state.scheduler.run_job(job["id"])

    board = client.get("/api/dashboard").json()
    saved = board["jobs"][0]
    assert saved["lastStatus"] == "ok" and "sync: updated" in saved["lastDetail"] and "email: sent" in saved["lastDetail"]
    assert (clone / "b.py").exists()
    assert reindexed == [project["id"]] and "re-indexed" in saved["lastDetail"]
    report = board["reports"][0]
    assert report["kind"] == "audit" and report["emailStatus"] == "sent"
    html = client.get(f"/api/reports/{report['id']}/html")
    assert html.status_code == 200 and "No verified issues." in html.text and "add b.py" in html.text
    assert "sandbox" in html.headers["content-security-policy"]
    assert board["repos"][0]["git"]["branch"] == "main"


def test_report_escapes_untrusted_content(client_and_project):
    client, app, store, project, seed, clone = client_and_project
    app.state.scheduler.audit_fn = lambda p: "<script>alert(1)</script>"
    job = client.post("/api/jobs", json={"projectId": project["id"], "kind": "audit", "schedule": "every 6h", "email": False}).json()["job"]
    app.state.scheduler.run_job(job["id"])
    report = client.get("/api/dashboard").json()["reports"][0]
    html = client.get(f"/api/reports/{report['id']}/html").text
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_jobs_validate_and_settings_never_expose_password(client_and_project, monkeypatch):
    client, app, store, project, *_ = client_and_project
    bad = client.post("/api/jobs", json={"projectId": project["id"], "kind": "report", "schedule": "whenever"})
    assert bad.status_code == 422
    assert client.post("/api/jobs", json={"projectId": "nope", "kind": "report", "schedule": "every 1h"}).status_code == 404
    assert client.put("/api/settings", json={"admin_email": "not-an-email"}).status_code == 422
    monkeypatch.setenv("COWORKER_SMTP_PASSWORD", "topsecret")
    body = client.put("/api/settings", json={"admin_email": "a@b.co", "smtp_host": "h"}).json()["settings"]
    assert body["smtpPasswordSet"] is True and "topsecret" not in str(body)

    job = client.post("/api/jobs", json={"projectId": project["id"], "kind": "report", "schedule": "every 2h"}).json()["job"]
    patched = client.patch(f"/api/jobs/{job['id']}", json={"enabled": False}).json()["job"]
    assert patched["enabled"] is False
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 200
    assert ops.list_jobs(store) == []
    assert client.get("/api/reports/missing/html").status_code == 404


def test_report_lists_every_finding_not_just_the_top_15():
    from coworker import reports

    findings = [{"severity": "low", "title": f"Finding {i}", "detail": "d", "path": f"f{i}.py"} for i in range(60)]
    review = {"filesScanned": 10, "agents": [{"id": "a", "name": "Agent", "summary": "s", "findings": findings}]}
    project = {"name": "demo", "path": "/x", "id": "p"}
    html = reports.build_html(project, {"isRepo": False}, None, review, None, "now", "audit")
    assert all(f"Finding {i}</b>" in html for i in range(60))
    assert "60 finding(s)" in html


def test_report_download_copies_into_downloads_folder(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from coworker.api.app import create_app
    from coworker.storage import ops
    from coworker.storage.sqlite import Store

    downloads = tmp_path / "dl"
    monkeypatch.setenv("COWORKER_DOWNLOADS_DIR", str(downloads))
    store = Store(tmp_path / "data")
    ops.ensure_tables(store)
    root = tmp_path / "proj"
    root.mkdir()
    project = store.add_project("p1", "my proj", str(root))
    folder = tmp_path / "data" / "reports" / "p1"
    folder.mkdir(parents=True)
    file = folder / "2026-01-01_000000-audit.html"
    file.write_text("<html>report</html>", encoding="utf-8")
    report_id = ops.add_report(store, "p1", "audit", file, "sum")
    rid = report_id["id"] if isinstance(report_id, dict) else report_id
    with TestClient(create_app(store=store, data_dir=tmp_path / "data", run_scheduler=False)) as client:
        first = client.post(f"/api/reports/{rid}/download")
        second = client.post(f"/api/reports/{rid}/download")
        assert client.post("/api/reports/nope/download").status_code == 404
    assert first.status_code == 200 and second.status_code == 200
    saved = [downloads / p for p in __import__("os").listdir(downloads)]
    assert len(saved) == 2 and all(p.read_text(encoding="utf-8") == "<html>report</html>" for p in saved)
    assert saved[0].name.startswith("my-proj-")
