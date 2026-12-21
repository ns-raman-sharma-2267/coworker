"""Headless Coworker scheduler: runs pulls, watches, reports and audits with no window open.

Start it with `coworker-scheduler` (or install the logon task: scripts/install-background-service.ps1).
It shares the desktop app's database, so set COWORKER_APP_DATA_DIR to the app's data folder
(the install script does this). If another process already leads the schedule it exits.
"""

import logging
import signal
import sys
import threading

from . import indexer, indexing
from .scheduler import Scheduler
from .storage import ops
from .storage.sqlite import Store


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("coworker.scheduler_service")
    store = Store()
    data_dir = store.data_dir
    ops.ensure_tables(store)

    scheduler = Scheduler(
        store,
        data_dir,
        reindex=lambda project_id: indexing.start_if_idle(store, indexer, data_dir, project_id),
    )
    if not scheduler.start():
        log.error("Another Coworker process is already running the schedule; exiting.")
        return 1
    log.info("Scheduler running (data: %s). Ctrl+C to stop.", data_dir)
    threading.Thread(
        target=indexing.resume_interrupted, args=(store, indexer, data_dir), daemon=True
    ).start()

    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    try:
        stop.wait()
    finally:
        scheduler.shutdown()
        log.info("Scheduler stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
