"""Hosting-provider integrations (GitHub, GitLab) for repo health beyond plain git.

Tokens are optional and read from the environment only (GITHUB_TOKEN, GITLAB_TOKEN); they are
sent as auth headers and never logged or returned. Providers without an API client here
(Bitbucket, Azure DevOps, self-hosted) still get git-level update detection from gitsync.
"""

import json
import logging
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

TTL = 300  # seconds; keeps us well inside unauthenticated rate limits
TIMEOUT = 8
_cache = {}
_lock = threading.Lock()


class ApiError(Exception):
    pass


def _get(url, headers):
    request = Request(url, headers={"User-Agent": "coworker-local", **headers})
    try:
        with urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - https URLs we build
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise ApiError("not found, private, or rate-limited — set a token to see more") from exc
        raise ApiError(f"HTTP {exc.code}") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise ApiError("provider unreachable") from exc


def _first(*calls):
    """Run independent API calls; a failure in one keeps the rest of the summary."""
    results, errors = [], []
    for call in calls:
        try:
            results.append(call())
        except ApiError as exc:
            results.append(None)
            errors.append(str(exc))
    return results, errors


def _github(remote):
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {})}
    base = f"https://api.github.com/repos/{quote(remote['owner'], safe='/')}/{quote(remote['repo'])}"
    repo = _get(base, headers)  # a failure here means nothing else will work either
    branch = repo.get("default_branch") or "main"
    (pulls, commit, runs), errors = _first(
        lambda: _get(f"{base}/pulls?state=open&per_page=100", headers),
        lambda: _get(f"{base}/commits/{quote(branch)}", headers),
        lambda: _get(f"{base}/actions/runs?per_page=1", headers),
    )
    run = ((runs or {}).get("workflow_runs") or [None])[0]
    info = (commit or {}).get("commit") or {}
    return {
        "defaultBranch": branch,
        "pushedAt": repo.get("pushed_at"),
        "private": repo.get("private"),
        "openPrs": len(pulls) if pulls is not None else None,
        "openIssues": max(0, (repo.get("open_issues_count") or 0) - (len(pulls) if pulls is not None else 0)),
        "latestCommit": {
            "sha": (commit or {}).get("sha", "")[:7],
            "message": (info.get("message") or "").splitlines()[0] if info.get("message") else "",
            "date": (info.get("author") or {}).get("date"),
        } if commit else None,
        "ci": {"name": run.get("name"), "status": run.get("status"), "conclusion": run.get("conclusion")} if run else None,
        "errors": errors,
    }


def _gitlab(remote):
    token = os.environ.get("GITLAB_TOKEN")
    headers = {"PRIVATE-TOKEN": token} if token else {}
    project = quote(f"{remote['owner']}/{remote['repo']}", safe="")
    base = f"https://{remote['host']}/api/v4/projects/{project}"
    repo = _get(base, headers)
    branch = repo.get("default_branch") or "main"
    (mrs, commits, pipes), errors = _first(
        lambda: _get(f"{base}/merge_requests?state=opened&per_page=100", headers),
        lambda: _get(f"{base}/repository/commits?ref_name={quote(branch)}&per_page=1", headers),
        lambda: _get(f"{base}/pipelines?per_page=1", headers),
    )
    commit = (commits or [None])[0]
    pipe = (pipes or [None])[0]
    return {
        "defaultBranch": branch,
        "pushedAt": repo.get("last_activity_at"),
        "private": repo.get("visibility") == "private",
        "openPrs": len(mrs) if mrs is not None else None,
        "openIssues": repo.get("open_issues_count"),
        "latestCommit": {"sha": commit["short_id"], "message": commit["title"], "date": commit["created_at"]} if commit else None,
        "ci": {"name": "pipeline", "status": pipe["status"], "conclusion": pipe["status"]} if pipe else None,
        "errors": errors,
    }


_CLIENTS = {"github": _github, "gitlab": _gitlab}


def summary(remote, force=False):
    """Cached provider summary for a parsed remote, or None if there is no API client for it."""
    if not remote:
        return None
    client = _CLIENTS.get(remote["provider"])
    if client is None or (remote["provider"] == "github" and remote["host"].lower() != "github.com"):
        return {"provider": remote["provider"], "api": False}
    key = (remote["provider"], remote["host"], remote["owner"], remote["repo"])
    with _lock:
        hit = _cache.get(key)
        if hit and not force and time.monotonic() - hit[0] < TTL:
            return hit[1]
    try:
        data = {"provider": remote["provider"], "api": True, **client(remote)}
    except ApiError as exc:
        data = {"provider": remote["provider"], "api": True, "error": str(exc)}
    with _lock:
        _cache[key] = (time.monotonic(), data)
    return data
