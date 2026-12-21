"""Turn a recorded session into a replay plan.

Only two kinds of step can honestly be repeated: shell commands and questions to Coworker.
Everything else was *observed*, not done through Coworker (edits, app switches, idle), so it
is listed as skipped with the reason. Nothing here runs anything: the plan is advice, and the
UI executes each step through the normal endpoints, so project modes, the command policy and
approvals all apply exactly as if you had typed the command yourself.
"""

from .. import modes
from . import flags, store as sessions

SKIP_REASONS = {
    "file_changed": "File edits cannot be repeated automatically yet.",
    "git_commit": "Git history was recorded, not the command. Run the git command yourself.",
    "git_checkout": "Git history was recorded, not the command. Run the git command yourself.",
    "git_pull": "Git history was recorded, not the command. Run the git command yourself.",
    "git_rebase": "Git history was recorded, not the command. Run the git command yourself.",
    "git_reset": "Git history was recorded, not the command. Run the git command yourself.",
    "git_clone": "Git history was recorded, not the command. Run the git command yourself.",
    "git_other": "Git history was recorded, not the command. Run the git command yourself.",
    "app_switch": "Observation only: Coworker cannot switch apps for you.",
    "went_idle": "Observation only.",
    "back_from_idle": "Observation only.",
    "project_opened": "Navigation only.",
    "view_opened": "Navigation only.",
}


def _step(event, kind, text, project=None, verdict=None, reason=""):
    return {
        "eventId": event["id"],
        "ts": event["ts"],
        "kind": kind,  # command | ask | note | skip
        "text": text,
        "projectId": event["projectId"],
        "projectName": project["name"] if project else None,
        "verdict": verdict,  # allow | ask | deny (commands only)
        "reason": reason,
    }


def build_plan(store, session_id):
    if not flags.is_enabled(store, "routines.run_on_command"):
        raise sessions.ActivityError("Replay is turned off in settings.", 403)
    session = sessions.get_session(store, session_id)
    if session["status"] in sessions.ACTIVE:
        raise sessions.ActivityError("Stop recording before replaying this session.")
    steps = []
    for event in session["events"]:
        kind, payload = event["kind"], event["payload"]
        project = store.get_project(event["projectId"]) if event["projectId"] else None
        if kind in ("terminal_command", "chat_message"):
            text = str(payload.get("command" if kind == "terminal_command" else "text", ""))
            if not payload.get("replayable"):
                why = ("Part of it was masked when recorded (a secret, an email, your user folder name in a path, or odd spacing), so the original cannot be repeated safely."
                       if "replayable" in payload else "Recorded before replay existed.")
                steps.append(_step(event, "skip", text, project, reason=why))
            elif project is None:
                steps.append(_step(event, "skip", text, None, reason="Its project is no longer registered."))
            elif kind == "chat_message":
                steps.append(_step(event, "ask", text, project))
            else:
                settings = store.get_settings(project["id"])
                verdict = modes.evaluate_command(text, project["mode"], settings["allowedCommands"])
                steps.append(_step(event, "command", text, project, verdict["decision"], verdict["reason"]))
        elif kind == "note":
            steps.append(_step(event, "note", str(payload.get("text", ""))))
        else:
            label = {"file_changed": f"{payload.get('change', 'changed')} {payload.get('path', '')}",
                     "app_switch": f"Switched to {payload.get('app', '')}"}.get(kind, kind.replace("_", " "))
            steps.append(_step(event, "skip", label, project, reason=SKIP_REASONS.get(kind, "Cannot be repeated.")))
    runnable = sum(1 for s in steps if s["kind"] in ("command", "ask") and s["verdict"] != "deny")
    return {"sessionId": session_id, "label": session["label"], "steps": steps, "runnable": runnable}
