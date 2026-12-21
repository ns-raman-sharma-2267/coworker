"""Run one project's indexing job with persisted, throttled progress (shared by API + daemon)."""

import inspect
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from .locks import FileLock

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL = 0.75  # seconds between progress writes
START_GRACE_SECONDS = 60  # a claimed job with no lock holder must start within this long
STALL_SECONDS = 600  # a running job that reports no progress for this long is declared failed


def _describe(exc):
    """One readable line for the UI: what went wrong, and that retrying resumes."""
    detail = " ".join(str(exc).split())[:200] if exc is not None else ""
    kind = type(exc).__name__ if exc is not None else "Error"
    return f"Indexing failed ({kind}{': ' + detail if detail else ''}). Retry: it resumes from the last checkpoint."


def reconcile_stuck(store, data_dir, now=None):
    """Fail any project left on 'indexing' with nothing actually working on it.

    Two cases: the job was claimed but no process holds its lock (it never started), or the
    lock is held but no progress has been reported for STALL_SECONDS (it hung). Returns the ids."""
    now = now or datetime.now(UTC)
    fixed = []
    for project_id, beat in store.indexing_heartbeats().items():
        try:
            idle = (now - datetime.fromisoformat(beat)).total_seconds()
        except (TypeError, ValueError):
            idle = STALL_SECONDS + 1
        lock = FileLock(Path(data_dir) / "locks" / f"index-{project_id}.lock")
        if lock.is_locked_elsewhere():
            if idle < STALL_SECONDS:
                continue
            error = "Indexing stalled: no progress for 10 minutes. Retry: it resumes from the last checkpoint."
        else:
            if idle < START_GRACE_SECONDS:
                continue
            error = "Indexing did not start or stopped unexpectedly. Retry: it resumes from the last checkpoint."
        if store.fail_indexing(project_id, error):
            logger.warning("Project %s left on 'indexing' with no activity; marked failed", project_id)
            fixed.append(project_id)
    return fixed

def _accepts_progress(function):
    try:
        params = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False
    return "progress" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def run_index(store, indexer_module, data_dir, project_id):
    """Index a project already marked 'indexing'. Never raises; records the outcome."""
    project = store.get_project(project_id)
    if project is None:
        return
    try:
        with (lock := FileLock(Path(data_dir) / "locks" / f"index-{project_id}.lock")):
            if not lock.acquire():
                return  # another live process holds the lock and will record the outcome
            try:
                _run_locked(store, indexer_module, data_dir, project)
            finally:
                _release_if_still_indexing(store, project_id)
    except Exception:
        # e.g. the lock file could not be opened: without this the project stays 'indexing' forever
        logger.exception("Indexing could not run for project %s", project_id)
        _release_if_still_indexing(store, project_id)


def _release_if_still_indexing(store, project_id):
    """Never leave a project on 'indexing' once its job has ended, however it ended."""
    try:
        current = store.get_project(project_id)
        if current and current["indexStatus"] == "indexing":
            store.set_index_state(
                project_id, "failed", error="Indexing stopped unexpectedly. Retry: it resumes from the last checkpoint."
            )
    except Exception:
        logger.exception("Could not reset indexing state for project %s", project_id)


def _run_locked(store, indexer_module, data_dir, project):
    project_id = project["id"]
    last_write = 0.0

    def progress(done, total, current, stats):
        nonlocal last_write
        now = time.monotonic()
        if done >= total or now - last_write >= PROGRESS_INTERVAL:
            last_write = now
            store.set_progress(project_id, done, total, current, stats)

    try:
        if not Path(project["path"]).is_dir():
            raise FileNotFoundError("The registered project folder is unavailable.")
        kwargs = {"data_dir": data_dir}
        if _accepts_progress(indexer_module.index_project):
            kwargs["progress"] = progress
        stats = indexer_module.index_project(project["path"], project_id, **kwargs)
    except Exception:
        logger.exception("Indexing failed for project %s", project_id)
        store.set_index_state(project_id, "failed", error=_describe(sys.exc_info()[1]))
        return
    store.set_index_state(project_id, "indexed", stats=stats)
    done = stats.get("indexed", 0) + stats.get("skipped", 0)
    store.set_progress_final(project_id, done)


def start_if_idle(store, indexer_module, data_dir, project_id):
    """Claim and run indexing unless it is already running. Returns True if it ran."""
    if not store.try_start_indexing(project_id):
        return False
    run_index(store, indexer_module, data_dir, project_id)
    return True


def resume_interrupted(store, indexer_module, data_dir):
    """Continue every project whose indexing was cut short (checkpointed, so it skips done files)."""
    resumed = []
    for project_id in store.interrupted_project_ids():
        if start_if_idle(store, indexer_module, data_dir, project_id):
            resumed.append(project_id)
    return resumed
