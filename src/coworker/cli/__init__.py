import re
import shutil

_SECRET_PATTERNS = (
    (
        re.compile(r"(?i)\b(?:sk-ant-[A-Za-z0-9_-]+|gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)\b"),
        "[redacted]",
    ),
    (
        re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/-]+=*"),
        r"\1[redacted]",
    ),
    (
        re.compile(r"(?i)\b(ANTHROPIC_API_KEY|GITHUB_TOKEN|GH_TOKEN|OPENAI_API_KEY)\s*=\s*[^\s,;]+"),
        r"\1=[redacted]",
    ),
)


def public_error_message(error):
    message = str(error)
    for pattern, replacement in _SECRET_PATTERNS:
        message = pattern.sub(replacement, message)
    return message[:1000] or "The local AI CLI failed without an error message."


class CLIError(RuntimeError):
    pass


class CLIUnavailableError(CLIError):
    pass


def getCLI():
    claude_available = shutil.which("claude") is not None
    copilot_available = shutil.which("copilot") is not None
    if not claude_available and not copilot_available:
        raise CLIUnavailableError(
            "Neither Claude nor Copilot CLI was found on PATH. Install one and restart the terminal."
        )

    def ask(prompt, allowed_tools=(), project_root=None):
        failures = []
        if claude_available:
            from .claude import Claude, ClaudeError

            try:
                claude_tools = allowed_tools or (
                    ("Read", "Grep", "Glob") if project_root is not None else ()
                )
                response = Claude().ask_claude(
                    prompt,
                    allowed_tools=claude_tools,
                    project_root=project_root,
                )
                result = response.get("result")
                if not isinstance(result, str):
                    raise CLIError("Claude CLI response did not contain a text result.")
                return result
            except ClaudeError as exc:
                failures.append(f"Claude CLI failed: {exc}")

        if copilot_available:
            from .copilot import Copilot, CopilotError

            try:
                events = Copilot().ask_copilot(
                    prompt,
                    allowed_tools=allowed_tools if project_root is None else (),
                    project_root=project_root,
                )
                messages = [
                    event["data"]["content"]
                    for event in events
                    if event.get("type") == "assistant.message"
                    and isinstance(event.get("data"), dict)
                    and isinstance(event["data"].get("content"), str)
                ]
                if not messages:
                    raise CopilotError(
                        "Copilot CLI response did not contain an assistant message."
                    )
                return "\n".join(messages)
            except CopilotError as exc:
                failures.append(f"Copilot CLI failed: {exc}")

        raise CLIError(" ".join(failures))

    return ask
