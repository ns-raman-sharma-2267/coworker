"""Project modes, per-project settings validation, and the shell-command policy.

Modes are enforced server-side (the UI only reflects them):
  read        Q&A with read-only file tools. No edits, no commands.
  edit        + Edit/Write inside the project folder. No commands.
  supervised  + shell commands, every one needs the user's approval.
  trusted     + shell commands; ones matching the project's allow-list run without asking,
              everything else still asks. Hard-blocked commands are never run in any mode.
"""

import re

MODES = ("read", "edit", "supervised", "trusted")
MODE_INFO = [
    {"id": "read", "label": "Read only", "description": "Ask questions. Coworker can read and search files but never change anything."},
    {"id": "edit", "label": "Edit files", "description": "The agent may edit and create files in this project. No terminal."},
    {"id": "supervised", "label": "Edit + ask before commands", "description": "Edits allowed. Every terminal command needs your approval first."},
    {"id": "trusted", "label": "Edit + allow-listed commands", "description": "Commands on your allow-list run automatically; anything else still asks. Dangerous commands are always blocked."},
]

DEFAULT_SETTINGS = {
    "mode": "read",
    "defaultAgentId": "",
    "instructions": "",
    "allowedCommands": [],
    "extraExcludeDirs": [],
    "commandTimeoutSec": 120,
    "autoReindexOnPull": True,
}

MAX_COMMAND_CHARS = 4000
_SHELL_META = re.compile(r"[;&|<>`$()\r\n]")
# Interpreters / privilege tools make an allow-list entry equivalent to "allow anything".
_BAD_ALLOW_HEADS = {
    "sh", "bash", "zsh", "fish", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "sudo", "su",
    "doas", "eval", "iex", "invoke-expression", "start-process", "env", "xargs", "rm", "del", "rmdir", "rd",
    "remove-item", "format", "curl", "wget", "invoke-webrequest", "iwr", "ssh", "scp", "nc", "ncat",
}

# (pattern, reason). Matched case-insensitively against the whole command line.
_DENY = [
    (r"\brm\s+(-\w+\s+)*-\w*[rf]\w*\s+(-\w+\s+)*(/|~|\$home|\*|\.\.?)(/?\*?)(\s|$)", "recursive delete of a root, home or wildcard path"),
    (r"\b(del|erase)\b.*\s/[sq]\b.*\s[a-z]:\\?(\s|$)", "recursive delete of a whole drive"),
    (r"\b(rd|rmdir)\b.*\s/s\b.*\s[a-z]:\\?(\s|$)", "recursive delete of a whole drive"),
    (r"remove-item\b.*-recurse.*\s[a-z]:\\?(\s|$)", "recursive delete of a whole drive"),
    (r"\bformat(\.com)?\s+[a-z]:", "formatting a drive"),
    (r"\bmkfs(\.\w+)?\b", "creating a filesystem"),
    (r"\bdd\b.*\bof=/dev/", "writing to a raw device"),
    (r"\b(shutdown|reboot|halt|poweroff)\b", "shutting down the machine"),
    (r":\(\)\s*\{", "fork bomb"),
    (r"(curl|wget|iwr|invoke-webrequest)\b[^|]*\|\s*(sudo\s+)?(sh|bash|zsh|iex|powershell|pwsh)\b", "piping a download into a shell"),
    (r"\bchmod\s+(-\w+\s+)*[0-7]*777\s+/(\s|$)", "opening permissions on the filesystem root"),
    (r"\b(reg|regedit)\s+(delete|import)\b", "editing the registry"),
    (r"\bgit\s+push\b.*(--force|\s-f\b)", "force-pushing history"),
]
_DENY_RE = [(re.compile(p, re.IGNORECASE), why) for p, why in _DENY]


def normalize_mode(value):
    return value if value in MODES else "read"


def can_edit(mode):
    return normalize_mode(mode) in ("edit", "supervised", "trusted")


def can_run(mode):
    return normalize_mode(mode) in ("supervised", "trusted")


def agent_tools(mode):
    tools = ("Read", "Grep", "Glob")
    return tools + (("Edit", "Write") if can_edit(mode) else ())


def _norm(command):
    return " ".join(command.split())


def evaluate_command(command, mode, allowed=()):
    """-> {'decision': 'deny'|'allow'|'ask', 'reason': str}. Never raises."""
    command = command or ""
    if not command.strip():
        return {"decision": "deny", "reason": "Empty command."}
    if len(command) > MAX_COMMAND_CHARS:
        return {"decision": "deny", "reason": f"Command is longer than {MAX_COMMAND_CHARS} characters."}
    if not can_run(mode):
        return {"decision": "deny", "reason": f"Commands are disabled in {normalize_mode(mode)} mode. Change the project mode to run commands."}
    for pattern, why in _DENY_RE:
        if pattern.search(command):
            return {"decision": "deny", "reason": f"Blocked for safety: {why}."}
    if normalize_mode(mode) == "trusted" and not _SHELL_META.search(command):
        line = _norm(command)
        for entry in allowed:
            entry = _norm(entry)
            if entry and (line == entry or line.startswith(entry + " ")):
                return {"decision": "allow", "reason": f"Matches allow-list entry '{entry}'."}
    return {"decision": "ask", "reason": "Needs your approval."}


def _clean_command_entry(entry):
    entry = _norm(str(entry))
    if not entry:
        return None
    if len(entry) > 200:
        raise ValueError("Allowed commands must be 200 characters or fewer.")
    if _SHELL_META.search(entry):
        raise ValueError(f"'{entry}': allow-list entries cannot contain shell operators (; & | < > ` $ ( )).")
    if entry.split()[0].lower() in _BAD_ALLOW_HEADS:
        raise ValueError(f"'{entry}': '{entry.split()[0]}' is too powerful to allow-list; allow a specific tool instead (e.g. 'npm test').")
    return entry


def validate_settings(values):
    """Validate a partial settings dict and return the cleaned partial. Raises ValueError."""
    out = {}
    if "mode" in values:
        if values["mode"] not in MODES:
            raise ValueError(f"Mode must be one of: {', '.join(MODES)}.")
        out["mode"] = values["mode"]
    if "defaultAgentId" in values:
        out["defaultAgentId"] = str(values["defaultAgentId"] or "")[:300]
    if "instructions" in values:
        text = str(values["instructions"] or "").strip()
        if len(text) > 4000:
            raise ValueError("Project instructions must be 4000 characters or fewer.")
        out["instructions"] = text
    if "allowedCommands" in values:
        entries = []
        for raw in values["allowedCommands"] or []:
            entry = _clean_command_entry(raw)
            if entry and entry not in entries:
                entries.append(entry)
        if len(entries) > 50:
            raise ValueError("At most 50 allowed commands.")
        out["allowedCommands"] = entries
    if "extraExcludeDirs" in values:
        dirs = []
        for raw in values["extraExcludeDirs"] or []:
            name = str(raw).strip().strip("/\\")
            if not name:
                continue
            if "/" in name or "\\" in name or name in (".", "..") or len(name) > 100:
                raise ValueError(f"'{name}' must be a single folder name (no slashes).")
            if name not in dirs:
                dirs.append(name)
        if len(dirs) > 50:
            raise ValueError("At most 50 excluded folders.")
        out["extraExcludeDirs"] = dirs
    if "commandTimeoutSec" in values:
        seconds = int(values["commandTimeoutSec"])
        if not 5 <= seconds <= 900:
            raise ValueError("Command timeout must be between 5 and 900 seconds.")
        out["commandTimeoutSec"] = seconds
    if "autoReindexOnPull" in values:
        out["autoReindexOnPull"] = bool(values["autoReindexOnPull"])
    return out
