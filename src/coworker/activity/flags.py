"""Feature flags for the behavior-learning feature.

Flags are enforced server-side (the UI only reflects them). A flag whose feature is not built
yet is `available: False` and cannot be switched on, so the Settings screen never promises
something that does nothing.
"""

import json

from ..storage import ops

STATE_KEY = "activity.flags"

# key -> (default, available, label, description)
FLAGS = {
    "learning.teach_mode": (True, True, "Teach mode", "Record work sessions with the widget Start/Stop button."),
    "learning.auto_observe": (False, False, "Auto-observe", "Detect work sessions automatically in the background."),
    "learning.window_tracking": (True, True, "App tracking", "While recording, note which kind of app you switch to (never window titles) and when you go idle."),
    "learning.suggestions": (True, False, "Suggestions", "Propose patterns found in repeated sessions."),
    "voice.tts": (False, True, "Spoken feedback", "Coworker speaks short confirmations using this computer's voice."),
    "voice.proactive_speak": (False, False, "Proactive voice", "Coworker speaks suggestions on its own."),
    "voice.stt": (False, False, "Voice commands", "Control the widget by voice."),
    "background.jobs": (True, False, "Background jobs", "Hand work to Coworker to do while you keep working."),
    "background.suggest_delegation": (False, False, "Suggest delegation", "Coworker offers to take repeated work."),
    "routines.run_on_command": (True, True, "Replay sessions", "Re-run the commands and questions of a recorded session, with your approval."),
    "routines.auto_run": (False, False, "Auto-run", "Run promoted routines without asking."),
    "productivity.tracking": (True, False, "Productivity", "Local-only focus and time statistics."),
    "productivity.nudges": (False, False, "Nudges", "Proactive productivity reminders."),
}


class FlagError(ValueError):
    pass


def _stored(store):
    try:
        data = json.loads(ops.get_state(store, STATE_KEY, "{}"))
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get_flags(store):
    """-> {key: bool}; unavailable features are always off."""
    stored = _stored(store)
    result = {}
    for key, (default, available, _label, _desc) in FLAGS.items():
        value = stored.get(key, default)
        # A feature that is not built yet is always off, whatever its default says.
        result[key] = bool(value) if available and isinstance(value, bool) else (default if available else False)
    return result


def describe(store):
    values = get_flags(store)
    return [
        {"key": key, "label": label, "description": desc, "enabled": values[key], "available": available}
        for key, (_default, available, label, desc) in FLAGS.items()
    ]


def is_enabled(store, key):
    return get_flags(store).get(key, False)


def set_flags(store, changes):
    """Validate then persist; returns the list of keys that actually changed."""
    for key, value in changes.items():
        if key not in FLAGS:
            raise FlagError(f"Unknown setting: {key}")
        if not isinstance(value, bool):
            raise FlagError(f"{key} must be true or false.")
        if value and not FLAGS[key][1]:
            raise FlagError(f"{FLAGS[key][2]} is not available yet.")
    before = get_flags(store)
    stored = _stored(store)
    stored.update(changes)
    ops.put_state(store, STATE_KEY, json.dumps(stored))
    after = get_flags(store)
    return [key for key in FLAGS if before[key] != after[key]]
