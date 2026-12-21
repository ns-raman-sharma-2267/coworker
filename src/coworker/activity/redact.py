"""Redaction applied to everything before it is stored.

Rules: secrets are masked, home-directory user names are masked, and files that are secret by
nature (.env, keys, credentials) are blocked outright, so not even their name is kept.
"""

import re

MAX_TEXT = 500

_BLOCKED_NAME = re.compile(
    r"(^|[\\/])(\.env(\..*)?|id_rsa|id_ed25519|credentials(\.json)?|secrets?(\.json|\.ya?ml)?|"
    r"[^\\/]*\.(pem|key|pfx|p12|kdbx))$",
    re.IGNORECASE,
)

_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.DOTALL), "[private-key]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), "Bearer [token]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b"), "[jwt]"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}"), "[api-key]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[github-token]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[github-token]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[aws-key]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[slack-token]"),
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)\b"
            r"(\s*[=:]\s*|\s+)(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1=[redacted]",
    ),
    (re.compile(r"(?i)(://[^/\s:@]+:)[^@/\s]+@"), r"\1[redacted]@"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
]
_USER_DIR = re.compile(r"(?i)((?:[A-Z]:)?[\\/](?:Users|home)[\\/])[^\\/\s]+")


def is_blocked_path(path):
    return bool(path) and bool(_BLOCKED_NAME.search(str(path)))


def redact_text(value, limit=MAX_TEXT):
    if value is None:
        return ""
    text = str(value)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    text = _USER_DIR.sub(r"\1<user>", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def is_clean(value):
    """True only if redaction would leave `value` exactly as typed. A command or question that
    redaction changed (masked secret, collapsed spaces, truncation) is NOT safe to replay."""
    text = str(value)
    return 0 < len(text) <= MAX_TEXT and redact_text(text) == text


def redact_payload(payload):
    """Redact every string in a (small) JSON-like payload. A blocked file path blanks the payload."""
    if not isinstance(payload, dict):
        return {}
    path = payload.get("path")
    if path and is_blocked_path(path):
        return {"blocked": True, "reason": "sensitive file"}
    clean = {}
    for key, value in list(payload.items())[:20]:
        if isinstance(value, str):
            clean[str(key)[:40]] = redact_text(value)
        elif isinstance(value, (int, float, bool)) or value is None:
            clean[str(key)[:40]] = value
    return clean
