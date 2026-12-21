"""Self-contained HTML repo reports (inline CSS, everything escaped, no scripts)."""

from datetime import UTC, datetime
from html import escape
from pathlib import Path

from . import agents, gitsync, integrations
from .storage import ops

_CSS = """
body{font:15px/1.55 -apple-system,Segoe UI,Inter,sans-serif;background:#f6f1ea;color:#2d2923;margin:0;padding:32px}
.wrap{max-width:900px;margin:0 auto}h1{margin:0 0 4px}h2{margin:28px 0 8px;font-size:18px}
.muted{color:#7d7467}.card{background:#fffdf9;border:1px solid #e8dfd3;border-radius:14px;padding:16px 18px;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stat b{display:block;font-size:24px}.pill{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;border:1px solid #e8dfd3}
.high{background:#fff3f0;color:#9c2f1c}.medium{background:#fff6e8;color:#92560f}.low,.info{background:#f1f6f1;color:#2f6b4f}
li{margin:4px 0}code,pre{font-family:ui-monospace,Consolas,monospace;font-size:13px}
pre{white-space:pre-wrap;background:#2b2620;color:#f1e9de;border-radius:10px;padding:14px;overflow:auto}
"""


def _list(items):
    return "<ul>" + "".join(f"<li>{escape(str(i))}</li>" for i in items) + "</ul>" if items else '<p class="muted">None.</p>'


def build_html(project, git, sync_result, review, audit, generated_at, kind, hosting=None):
    findings = [f for a in review["agents"] for f in a["findings"]]
    by_sev = {s: sum(1 for f in findings if f["severity"] == s) for s in ("high", "medium", "low", "info")}
    stats = [
        ("Files scanned", review["filesScanned"]),
        ("High", by_sev["high"]),
        ("Medium", by_sev["medium"]),
        ("Low / info", by_sev["low"] + by_sev["info"]),
    ]
    parts = [
        f"<h1>{escape(project['name'])}</h1>",
        f'<p class="muted">{escape(kind.title())} report · {escape(generated_at)} · {escape(project["path"])}</p>',
        '<div class="grid">' + "".join(f'<div class="card stat"><b>{v}</b>{escape(k)}</div>' for k, v in stats) + "</div>",
    ]
    if git.get("isRepo"):
        last = git.get("lastCommit") or {}
        parts += [
            "<h2>Repository</h2>",
            f'<div class="card">Branch <code>{escape(str(git.get("branch")))}</code> at <code>{escape(str(git.get("head")))}</code>'
            f'{" · local changes present" if git.get("dirty") else ""}'
            f'<br><span class="muted">Last commit: {escape(str(last.get("subject", "")))} — {escape(str(last.get("author", "")))}</span></div>',
        ]
    if sync_result:
        parts += [
            "<h2>Sync</h2>",
            f'<div class="card"><span class="pill">{escape(sync_result["status"])}</span> {escape(sync_result["detail"])}'
            f'{_list(sync_result["commits"])}</div>',
        ]
    if hosting and hosting.get("api") and not hosting.get("error"):
        ci = hosting.get("ci") or {}
        latest = hosting.get("latestCommit") or {}
        parts += [
            f"<h2>Hosting ({escape(hosting['provider'])})</h2>",
            '<div class="card">'
            f'Open PRs/MRs: <b>{escape(str(hosting.get("openPrs", "?")))}</b> · Open issues: <b>{escape(str(hosting.get("openIssues", "?")))}</b>'
            f' · CI: <b>{escape(str(ci.get("conclusion") or ci.get("status") or "n/a"))}</b>'
            f'<br><span class="muted">Latest on {escape(str(hosting.get("defaultBranch")))}: {escape(str(latest.get("message", "")))}</span></div>',
        ]
    parts += ["<h2>Commits in the last 24 hours</h2>", f'<div class="card">{_list(gitsync.recent_commits(project["path"]) if git.get("isRepo") else [])}</div>']
    parts.append("<h2>Static scan</h2>")
    for agent in review["agents"]:
        top = sorted(agent["findings"], key=lambda f: ("high", "medium", "low", "info").index(f["severity"]))  # all of them
        rows = "".join(
            f'<li><span class="pill {escape(f["severity"])}">{escape(f["severity"])}</span> <b>{escape(f["title"])}</b> — '
            f'{escape(f["detail"])} <code>{escape(f.get("path", ""))}{":" + str(f["line"]) if f.get("line") else ""}</code></li>'
            for f in top
        )
        parts.append(
            f'<div class="card"><b>{escape(agent["name"])}</b> <span class="muted">· {len(top)} finding(s)</span>'
            f'<div class="muted">{escape(agent["summary"])}</div>'
            f'{"<ul>" + rows + "</ul>" if rows else ""}</div>'
        )
    if audit is not None:
        parts += ["<h2>Audit</h2>", f'<div class="card"><pre>{escape(audit)}</pre></div>']
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(project['name'])} — {escape(kind)} report</title>"
        f"<style>{_CSS}</style></head><body><div class=\"wrap\">{''.join(parts)}</div></body></html>"
    )


def generate(store, data_dir, project, kind, sync_result=None, audit_fn=None):
    """Write the report file, record it, and return (report_id, html, summary)."""
    root = Path(project["path"])
    git = gitsync.info(root)
    review = agents.review_project(root, project["name"])
    try:
        hosting = integrations.summary(gitsync.remote_info(root))
    except Exception:  # provider hiccups must never block a report
        hosting = None
    audit = None
    if kind == "audit" and audit_fn is not None:
        try:
            audit = audit_fn(project)
        except Exception as exc:  # the static scan is still worth sending
            audit = f"AI audit unavailable: {exc}"
    now = datetime.now(UTC)
    html = build_html(project, git, sync_result, review, audit, now.strftime("%Y-%m-%d %H:%M UTC"), kind, hosting)
    folder = Path(data_dir) / "reports" / project["id"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{now:%Y-%m-%d_%H%M%S}-{kind}.html"
    path.write_text(html, encoding="utf-8")
    findings = [f for a in review["agents"] for f in a["findings"]]
    high = sum(1 for f in findings if f["severity"] == "high")
    summary = f"{review['filesScanned']} files · {len(findings)} findings ({high} high)"
    return ops.add_report(store, project["id"], kind, path, summary), html, summary


def notice_html(project, remote, found):
    """Short 'new upstream commits' email body."""
    link = f'<p><a href="{escape(remote["webUrl"])}">{escape(remote["webUrl"])}</a></p>' if remote else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<style>{_CSS}</style></head><body><div class=\"wrap\">"
        f"<h1>{escape(project['name'])}</h1>"
        f'<p class="muted">{found["behind"]} new commit(s) on <code>{escape(str(found.get("upstream")))}</code> '
        f"(now at <code>{escape(str(found.get('remoteHead')))}</code>). Nothing was pulled.</p>"
        f'<div class="card">{_list(found["incoming"])}</div>{link}</div></body></html>'
    )
