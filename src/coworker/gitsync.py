"""Read-mostly git helpers. Pulls are fast-forward only and never touch a dirty tree."""

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

TIMEOUT = 90
_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


def _git(path, *args, timeout=TIMEOUT):
    return subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=_ENV,
        check=False,
    )


def _out(path, *args):
    result = _git(path, *args)
    return result.stdout.strip() if result.returncode == 0 else ""


def is_repo(path):
    try:
        return _out(path, "rev-parse", "--is-inside-work-tree") == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def info(path):
    """Branch, HEAD, last commit, dirty flag, ahead/behind. Two git calls (status v2 + log)."""
    if not Path(path).is_dir():
        return {"isRepo": False}
    try:
        status = _git(path, "status", "--porcelain=v2", "--branch")
    except (OSError, subprocess.SubprocessError):
        return {"isRepo": False}
    if status.returncode != 0:
        return {"isRepo": False}
    branch = head = None
    behind = ahead = None
    dirty = False
    for line in status.stdout.splitlines():
        if line.startswith("# branch.head "):
            branch = line.split(" ", 2)[2]
        elif line.startswith("# branch.oid "):
            head = line.split(" ", 2)[2][:7]
        elif line.startswith("# branch.ab "):
            plus, minus = line.split()[2:4]
            ahead, behind = int(plus), abs(int(minus))
        elif not line.startswith("#"):
            dirty = True
    last = _out(path, "log", "-1", "--format=%h%x1f%s%x1f%an%x1f%cI").split("")
    return {
        "isRepo": True,
        "branch": branch,
        "head": head if head and head != "(initia" else None,
        "dirty": dirty,
        "behind": behind,
        "ahead": ahead,
        "lastCommit": (
            {"hash": last[0], "subject": last[1], "author": last[2], "date": last[3]}
            if len(last) == 4
            else None
        ),
    }


def recent_commits(path, since="24 hours ago", limit=30):
    raw = _out(path, "log", f"--since={since}", f"-{limit}", "--format=%h %s (%an)")
    return [line for line in raw.splitlines() if line]


def sync(path):
    """Fetch, then `pull --ff-only` when the tree is clean. Returns {status, detail, commits}."""
    path = Path(path)
    if not path.is_dir() or not is_repo(path):
        return {"status": "skipped", "detail": "Not a git repository.", "commits": []}
    try:
        fetched = _git(path, "fetch", "--prune")
        if fetched.returncode != 0:
            return {"status": "failed", "detail": _short(fetched.stderr, "git fetch failed."), "commits": []}
        if _out(path, "status", "--porcelain"):
            return {
                "status": "skipped",
                "detail": "Local changes present; fetched but did not pull.",
                "commits": [],
            }
        before = _out(path, "rev-parse", "HEAD")
        pulled = _git(path, "pull", "--ff-only")
        if pulled.returncode != 0:
            return {"status": "failed", "detail": _short(pulled.stderr, "git pull failed."), "commits": []}
        after = _out(path, "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "failed", "detail": f"git unavailable: {exc}", "commits": []}
    if before == after:
        return {"status": "up-to-date", "detail": "Already up to date.", "commits": []}
    commits = _out(path, "log", f"{before}..{after}", "-30", "--format=%h %s (%an)").splitlines()
    return {"status": "updated", "detail": f"Pulled {len(commits)} new commit(s).", "commits": commits}


def _short(text, fallback):
    text = " ".join((text or "").split())
    return text[:300] or fallback


# ------------------------------------------------------------------ remote detection
_SCP = re.compile(r"^(?:[\w.-]+@)?(?P<host>[\w.-]+):(?P<path>[^/].*)$")


def parse_remote(url):
    """Provider/owner/repo from an origin URL. Credentials in the URL are never returned."""
    url = (url or "").strip()
    host = path = None
    if "://" in url:
        parsed = urlparse(url)
        host, path = parsed.hostname, parsed.path
    elif match := _SCP.match(url):
        host, path = match["host"], match["path"]
    if not host or not path:
        return None
    parts = [p for p in path.strip("/").removesuffix(".git").split("/") if p]
    if len(parts) < 2:
        return None
    lowered = host.lower()
    provider = (
        "github" if lowered == "github.com" or lowered.endswith(".github.com")
        else "gitlab" if "gitlab" in lowered
        else "bitbucket" if "bitbucket" in lowered
        else "azure" if "dev.azure.com" in lowered or lowered.endswith("visualstudio.com")
        else "git"
    )
    repo = parts[-1]
    owner = "/".join(parts[:-1])
    web = f"https://{host}/{owner}/{repo}" if provider != "azure" else f"https://{host}/{'/'.join(parts)}"
    return {"provider": provider, "host": host, "owner": owner, "repo": repo, "webUrl": web}


def remote_info(path):
    if not Path(path).is_dir() or not is_repo(path):
        return None
    return parse_remote(_out(path, "remote", "get-url", "origin"))


def check_updates(path):
    """Fetch and report commits on the upstream branch that are not local yet (read-only)."""
    path = Path(path)
    if not path.is_dir() or not is_repo(path):
        return {"status": "not-a-repo", "behind": 0, "incoming": [], "remoteHead": None}
    try:
        fetched = _git(path, "fetch", "--prune")
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "failed", "detail": f"git unavailable: {exc}", "behind": 0, "incoming": [], "remoteHead": None}
    if fetched.returncode != 0:
        return {"status": "failed", "detail": _short(fetched.stderr, "git fetch failed."), "behind": 0, "incoming": [], "remoteHead": None}
    upstream = _out(path, "rev-parse", "--abbrev-ref", "@{u}")
    if not upstream:
        return {"status": "no-upstream", "behind": 0, "incoming": [], "remoteHead": None}
    behind = int(_out(path, "rev-list", "--count", "HEAD..@{u}") or 0)
    incoming = _out(path, "log", "HEAD..@{u}", "-20", "--format=%h %s (%an)").splitlines() if behind else []
    return {
        "status": "updates" if behind else "current",
        "upstream": upstream,
        "behind": behind,
        "incoming": incoming,
        "remoteHead": _out(path, "rev-parse", "--short", "@{u}") or None,
    }
