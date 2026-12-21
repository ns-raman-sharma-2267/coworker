"""Run one shell command inside a project folder, streaming output, with a hard timeout."""

import os
import subprocess
import sys
import threading
import time
from queue import Empty, Queue

MAX_OUTPUT_BYTES = 200_000
_SECRET_ENV = {
    "ANTHROPIC_API_KEY", "HF_TOKEN", "HUGGINGFACE_HUB_TOKEN", "COWORKER_SMTP_PASSWORD",
    "GITHUB_TOKEN", "GITLAB_TOKEN", "OPENAI_API_KEY",
}


def child_env():
    return {k: v for k, v in os.environ.items() if k not in _SECRET_ENV}


def shell_argv(command):
    if sys.platform == "win32":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["/bin/sh", "-c", command]


def _kill_tree(proc):
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=10, check=False,
            )
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        proc.kill()


def run_command(command, cwd, timeout=120, emit=None):
    """Run `command` in `cwd`. Calls emit(kind, text) for 'output' chunks. Returns
    {'exitCode', 'timedOut', 'truncated', 'durationMs'}. Never raises for command failures."""
    emit = emit or (lambda kind, text: None)
    started = time.monotonic()
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
    try:
        proc = subprocess.Popen(
            shell_argv(command), cwd=str(cwd), env=child_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs,
        )
    except OSError as exc:
        emit("output", f"Could not start the shell: {exc}\n")
        return {"exitCode": -1, "timedOut": False, "truncated": False, "durationMs": 0}

    chunks: Queue = Queue()

    def pump():
        for line in iter(proc.stdout.readline, b""):
            chunks.put(line)
        chunks.put(None)

    threading.Thread(target=pump, daemon=True).start()
    sent, truncated, timed_out, done = 0, False, False, False
    while not done:
        if time.monotonic() - started > timeout and not timed_out:
            timed_out = True
            _kill_tree(proc)
        try:
            line = chunks.get(timeout=0.2)
        except Empty:
            if timed_out and time.monotonic() - started > timeout + 5:
                break
            continue
        if line is None:
            done = True
            continue
        if sent < MAX_OUTPUT_BYTES:
            piece = line[: MAX_OUTPUT_BYTES - sent]
            sent += len(piece)
            emit("output", piece.decode("utf-8", errors="replace"))
        elif not truncated:
            truncated = True
            emit("output", f"\n… output truncated at {MAX_OUTPUT_BYTES // 1000} KB …\n")
        if sent >= MAX_OUTPUT_BYTES:
            truncated = truncated or False
    if sent >= MAX_OUTPUT_BYTES:
        truncated = True
    try:
        code = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        code = -1
    if timed_out:
        emit("output", f"\n… stopped: exceeded the {timeout}s time limit …\n")
    return {
        "exitCode": code, "timedOut": timed_out, "truncated": truncated,
        "durationMs": int((time.monotonic() - started) * 1000),
    }
