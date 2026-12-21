from types import SimpleNamespace

import pytest

from coworker import cli
from coworker.cli.claude import ClaudeError
from coworker.cli.copilot import Copilot, CopilotError


def test_claude_failure_falls_back_to_copilot(monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        "coworker.cli.claude.Claude.ask_claude",
        lambda *args, **kwargs: (_ for _ in ()).throw(ClaudeError("not authenticated")),
    )
    monkeypatch.setattr(
        "coworker.cli.copilot.Copilot.ask_copilot",
        lambda *args, **kwargs: [
            {"type": "assistant.message", "data": {"content": "Project answer."}}
        ],
    )

    answer = cli.getCLI()("question", allowed_tools=())

    assert answer == "Project answer."


def test_missing_clis_raise_a_specific_setup_error(monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda _name: None)

    with pytest.raises(cli.CLIUnavailableError, match="Neither Claude nor Copilot"):
        cli.getCLI()


def test_cli_error_messages_redact_credentials():
    message = cli.public_error_message(
        "Claude failed: sk-ant-abcdefghijklmnop Bearer abcdef123 "
        "GITHUB_TOKEN=ghp_abcdefghijklmnop"
    )

    assert "sk-ant-" not in message
    assert "abcdef123" not in message
    assert "ghp_abcdefghijklmnop" not in message


def test_copilot_uses_plain_text_for_non_streaming_answers(monkeypatch):
    monkeypatch.setattr("coworker.cli.copilot.shutil.which", lambda _name: "copilot")
    commands = []

    def run(command, **_kwargs):
        commands.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout="OK\n",
            stderr="",
        )

    monkeypatch.setattr("coworker.cli.copilot.subprocess.run", run)

    events = Copilot().ask_copilot("Reply OK", allowed_tools=())

    assert events == [{"type": "assistant.message", "data": {"content": "OK"}}]
    assert "--available-tools" not in commands[0]
    assert commands[0][commands[0].index("--output-format") + 1] == "text"
    assert "--silent" in commands[0]


def test_copilot_scopes_chat_to_project_and_denies_writes_and_commands(monkeypatch, tmp_path):
    root = tmp_path.resolve()
    monkeypatch.setattr("coworker.cli.copilot.shutil.which", lambda _name: "copilot")
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr("coworker.cli.copilot.subprocess.run", run)

    Copilot().ask_copilot("Review this project", project_root=root)

    command, kwargs = commands[0]
    assert kwargs["cwd"] == root
    assert "--allow-tool=read" in command
    assert "--deny-tool=write" in command
    assert "--deny-tool=shell" in command
    assert "--deny-tool=url" in command


def test_copilot_spawns_node_directly_for_long_windows_prompts(monkeypatch, tmp_path):
    loader = tmp_path / "node_modules" / "@github" / "copilot" / "npm-loader.js"
    loader.parent.mkdir(parents=True)
    loader.touch()
    shim = tmp_path / "copilot.cmd"
    shim.touch()
    monkeypatch.setattr(
        "coworker.cli.copilot.shutil.which",
        lambda name: {"copilot": str(shim), "node": "node.exe"}.get(name),
    )
    commands = []

    def run(command, **_kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr("coworker.cli.copilot.subprocess.run", run)
    prompt = "project context " * 800

    Copilot().ask_copilot(prompt, allowed_tools=())

    assert commands[0][0] == "node.exe"
    assert commands[0][1] == str(loader)
    assert commands[0][commands[0].index("-p") + 1] == prompt
    assert len(" ".join(commands[0])) > 8191


def test_copilot_rejects_an_empty_text_response(monkeypatch):
    monkeypatch.setattr("coworker.cli.copilot.shutil.which", lambda _name: "copilot")
    monkeypatch.setattr(
        "coworker.cli.copilot.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout="  ", stderr=""
        ),
    )

    with pytest.raises(CopilotError, match="empty response"):
        Copilot().ask_copilot("Reply OK", allowed_tools=())
