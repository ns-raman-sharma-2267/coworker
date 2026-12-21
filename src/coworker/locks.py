"""Cross-process, non-blocking file locks (released automatically if the process dies)."""

import os
import sys
from pathlib import Path


class FileLock:
    def __init__(self, path):
        self.path = Path(path)
        self._handle = None

    def acquire(self):
        """Try to take the lock without waiting. Returns True on success."""
        if self._handle is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode())
        handle.flush()
        self._handle = handle
        return True

    def release(self):
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    @property
    def held(self):
        return self._handle is not None

    def is_locked_elsewhere(self):
        """True if another process currently holds this lock."""
        if self.held:
            return False
        probe = FileLock(self.path)
        if probe.acquire():
            probe.release()
            return False
        return True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False
