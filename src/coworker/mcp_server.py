"""Coworker as an MCP server (stdio). Same capabilities as the HTTP API, exposed as tools.

Run: `uv run coworker-mcp`. Errors are raised as ToolError so clients see a clean message.
stdout carries the protocol, so nothing here may print to it.
"""

import json
import logging
import os
import re
import shutil
import sys
import threading
import uuid
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from coworker import agent_library, agent_rag, agents, ask, gitsync, indexer, indexing, integrations, mailer, modes
from coworker import scheduler as scheduler_mod
from coworker import team, terminal
from coworker.cli import CLIError, public_error_message
from coworker.storage import ops
from coworker.storage.sqlite import Store

logger = logging.getLogger(__name__)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TITLE_MAX = 57


class Runtime:
    """Shared state, built lazily so importing this module has no side effects."""

    def __init__(self, store=None, data_dir=None, indexer_module=None, answerer=None, team_runner=None):
        self.store = store or Store()
        ops.ensure_tables(self.store)
        self.data_dir = Path(data_dir) if data_dir else self.store.data_dir
        self.indexer = indexer_module or indexer
        self.answerer = answerer or ask.answer_scoped
        self.team = team_runner or team.answer_team
        self.sched = scheduler_mod.Scheduler(
            self.store, self.data_dir,
            reindex=lambda pid: indexing.start_if_idle(self.store, self.indexer, self.data_dir, pid),
        )

    def project(self, project_id):
        p = self.store.get_project(project_id)
        if p is None:
            raise ToolError("Registered project was not found.")
        return p

    def chat(self, project_id, chat_id):
        project, chat = self.store.get_project(project_id), self.store.get_chat(project_id, chat_id)
        if project is None or chat is None:
            raise ToolError("Chat was not found in this registered project.")
        return project, chat

    def settings_view(self):
        v = ops.get_settings(self.store)
        return {
            "adminEmail": v.get("admin_email", ""),
            "smtpHost": v.get("smtp_host", ""),
            "smtpPort": int(v.get("smtp_port") or 587),
            "smtpUser": v.get("smtp_user", ""),
            "smtpFrom": v.get("smtp_from", ""),
            "smtpStarttls": v.get("smtp_starttls", "true") != "false",
            "smtpPasswordSet": bool(os.environ.get("COWORKER_SMTP_PASSWORD")),
            "emailConfigured": mailer.configured(v),
        }

    def persona(self, agent_id, question, settings):
        persona = None
        if agent_id:
            by_id = {a["id"]: a for a in agent_library.list_agents(self.data_dir)}
            agent = by_id.get(agent_id)
            if agent is None:
                raise ToolError("Agent was not found.")
            persona = agent_rag.build_persona(self.data_dir, agent, by_id, question)
        text = (settings.get("instructions") or "").strip()
        if not text:
            return persona
        block = f"Project instructions from the user (follow them):\n{text}"
        return f"{persona}\n\n{block}" if persona else block

    def record(self, chat, chat_id, content, answer, sources):
        if chat["title"] == "New chat":
            title = " ".join(content.split())
            self.store.title_chat_if_default(chat_id, title[:TITLE_MAX] + ("…" if len(title) > TITLE_MAX else ""))
        self.store.add_message(str(uuid.uuid4()), chat_id, "user", content)
        self.store.add_message(str(uuid.uuid4()), chat_id, "assistant", answer, sources=sources)


def _in_project(project, raw):
    root = Path(project["path"]).resolve(strict=True)
    candidate = Path(raw)
    candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if root != candidate and root not in candidate.parents:
        raise ToolError("Path is outside the registered project.")
    return candidate


def _report_file(rt, report_id):
    path = ops.report_path(rt.store, report_id)
    root = (rt.data_dir / "reports").resolve()
    if not path or root not in Path(path).resolve().parents or not Path(path).is_file():
        raise ToolError("Report was not found.")
    return Path(path).resolve()


def build_server(runtime=None):
    mcp = MCPServer("coworker")
    state = {"rt": runtime}

    def rt():
        if state["rt"] is None:
            state["rt"] = Runtime()
        return state["rt"]

    # ---- projects & indexing -------------------------------------------------
    @mcp.tool()
    def list_projects() -> dict:
        """List registered projects with index status."""
        r = rt()
        indexing.reconcile_stuck(r.store, r.data_dir)
        return {"projects": r.store.list_projects()}

    @mcp.tool()
    def register_project(name: str, path: str) -> dict:
        """Register a local folder as a project (read-only access to its files)."""
        r = rt()
        try:
            folder = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ToolError("Project folder does not exist.") from exc
        if not folder.is_dir():
            raise ToolError("Project path must be a folder.")
        try:
            project = r.store.add_project(str(uuid.uuid4()), name.strip() or folder.name, str(folder))
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise ToolError("This folder is already registered.") from exc
            raise
        return {"project": project}

    @mcp.tool()
    def start_index(project_id: str) -> dict:
        """Start indexing a project in the background; poll with index_status."""
        r = rt()
        indexing.reconcile_stuck(r.store, r.data_dir)
        project = r.project(project_id)
        if project["indexStatus"] == "indexing" or not r.store.try_start_indexing(project_id):
            raise ToolError("Indexing is already running for this project.")
        threading.Thread(
            target=indexing.run_index, args=(r.store, r.indexer, r.data_dir, project_id), daemon=True
        ).start()
        return {"status": "indexing"}

    @mcp.tool()
    def index_status(project_id: str) -> dict:
        """Indexing status and progress for a project."""
        r = rt()
        indexing.reconcile_stuck(r.store, r.data_dir)
        p = r.project(project_id)
        return {k: p[v] for k, v in (
            ("status", "indexStatus"), ("indexed", "indexed"), ("skipped", "skipped"),
            ("removed", "removed"), ("error", "indexError"), ("progress", "progress"))}

    @mcp.tool()
    def review_project(project_id: str) -> dict:
        """Static scan plus read-only architecture/anomaly/test reviews by the configured CLI."""
        p = rt().project(project_id)
        try:
            return {"report": agents.review_project_with_agents(p["path"], p["name"])}
        except CLIError as exc:
            raise ToolError(public_error_message(exc)) from exc

    @mcp.tool()
    def read_project_file(project_id: str, path: str, max_chars: int = 20000) -> dict:
        """Read a text file inside the registered project (path relative to project root)."""
        target = _in_project(rt().project(project_id), path)
        if not target.is_file():
            raise ToolError("File was not found.")
        text = target.read_text(encoding="utf-8", errors="replace")
        return {"path": str(target), "content": text[:max_chars], "truncated": len(text) > max_chars}

    # ---- chats ---------------------------------------------------------------
    @mcp.tool()
    def list_chats(project_id: str) -> dict:
        """List chats in a project."""
        r = rt()
        r.project(project_id)
        return {"chats": r.store.list_chats(project_id)}

    @mcp.tool()
    def create_chat(project_id: str, title: str = "New chat") -> dict:
        """Create a chat in a project."""
        r = rt()
        r.project(project_id)
        return {"chat": r.store.add_chat(str(uuid.uuid4()), project_id, title.strip() or "New chat")}

    @mcp.tool()
    def list_messages(project_id: str, chat_id: str) -> dict:
        """Messages of a chat."""
        r = rt()
        r.chat(project_id, chat_id)
        return {"messages": r.store.list_messages(chat_id)}

    @mcp.tool()
    def send_message(project_id: str, chat_id: str, content: str, agent_id: str | None = None) -> dict:
        """Ask a question answered from the project's index (read-only), optionally as a library agent."""
        r = rt()
        project, chat = r.chat(project_id, chat_id)
        settings = r.store.get_settings(project_id)
        meta = {"id": project["id"], "name": project["name"], "registeredPath": project["path"],
                "indexStatus": project["indexStatus"]}
        persona = r.persona(agent_id or settings["defaultAgentId"], content, settings)
        try:
            result = r.answerer(
                content, project_id=project_id, project_context=meta, data_dir=r.data_dir,
                conversation_history=r.store.list_messages(chat_id),
                **({"system_prompt": persona} if persona else {}),
            )
        except CLIError as exc:
            raise ToolError(public_error_message(exc)) from exc
        r.record(chat, chat_id, content, result["answer"], result["sources"])
        return {"answer": result["answer"], "sources": result["sources"]}

    @mcp.tool()
    def team_message(project_id: str, chat_id: str, content: str) -> dict:
        """Route to the best specialist agents in parallel (read-only) and synthesize one answer."""
        r = rt()
        project, chat = r.chat(project_id, chat_id)
        meta = {"id": project["id"], "name": project["name"], "registeredPath": project["path"],
                "indexStatus": project["indexStatus"]}
        try:
            result = r.team(content, project_id=project_id, project_context=meta, data_dir=r.data_dir,
                            conversation_history=r.store.list_messages(chat_id))
        except CLIError as exc:
            raise ToolError(public_error_message(exc)) from exc
        r.record(chat, chat_id, content, result["answer"], result["sources"])
        return {"answer": result["answer"], "agents": result.get("agents", [])}

    @mcp.tool()
    def agent_message(project_id: str, chat_id: str, content: str, agent_id: str | None = None) -> dict:
        """Let an agent edit files / run allow-listed commands, per the project's mode.

        No interactive approval over MCP: commands that need confirmation are denied.
        """
        r = rt()
        project, chat = r.chat(project_id, chat_id)
        mode = project["mode"]
        if mode == "read":
            raise ToolError("Project is in Read-only mode; change the project mode first.")
        root = Path(project["path"])
        if not root.is_dir():
            raise ToolError("Project folder is not available.")
        settings = r.store.get_settings(project_id)
        persona = r.persona(agent_id or settings["defaultAgentId"], content, settings)
        prompt = ask.build_agent_prompt(content, project, r.store.list_messages(chat_id), system_prompt=persona)
        from coworker.cli.claude import Claude

        try:
            result = Claude().ask_claude(
                prompt, allowed_tools=modes.agent_tools(mode), stream=True, timeout=900,
                project_root=root.resolve(), permission_mode="acceptEdits", on_event=lambda e: None,
            )
        except Exception as exc:
            logger.exception("Agent run failed")
            raise ToolError(public_error_message(exc)) from exc
        text = str(result.get("result") or "").strip() or "(No response.)"
        r.record(chat, chat_id, content, text, [])
        return {"answer": text}

    # ---- agent library -------------------------------------------------------
    @mcp.tool()
    def list_agents() -> dict:
        """List library and custom agents."""
        return {"agents": [agent_library.public(a) for a in agent_library.list_agents(rt().data_dir)]}

    @mcp.tool()
    def create_agent(name: str, prompt: str, description: str = "") -> dict:
        """Create a custom agent."""
        try:
            return {"agent": agent_library.public(
                agent_library.create_agent(rt().data_dir, name.strip(), description.strip(), prompt))}
        except FileExistsError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool()
    def delete_agent(agent_id: str) -> dict:
        """Delete a custom agent."""
        try:
            removed = agent_library.delete_agent(rt().data_dir, agent_id)
        except PermissionError as exc:
            raise ToolError(str(exc)) from exc
        if not removed:
            raise ToolError("Agent was not found.")
        return {"deleted": agent_id}

    @mcp.tool()
    def warm_agent_library() -> dict:
        """Index the agent library for retrieval (blocking)."""
        r = rt()
        return {"updated": agent_rag.ensure_indexed(r.data_dir, agent_library.list_agents(r.data_dir))}

    # ---- project settings, modes, terminal -----------------------------------
    @mcp.tool()
    def list_modes() -> dict:
        """Available project permission modes."""
        return {"modes": modes.MODE_INFO}

    @mcp.tool()
    def get_project_settings(project_id: str) -> dict:
        """Per-project settings."""
        r = rt()
        r.project(project_id)
        return {"settings": r.store.get_settings(project_id)}

    @mcp.tool()
    def put_project_settings(project_id: str, settings: dict) -> dict:
        """Replace per-project settings (validated)."""
        r = rt()
        r.project(project_id)
        try:
            values = modes.validate_settings(settings)
        except (ValueError, TypeError) as exc:
            raise ToolError(str(exc)) from exc
        return {"settings": r.store.put_settings(project_id, values)}

    @mcp.tool()
    def run_terminal_command(project_id: str, command: str, confirmed: bool = False) -> dict:
        """Run a shell command in the project folder, subject to the project's mode and allow-list."""
        r = rt()
        project = r.project(project_id)
        root = Path(project["path"])
        if not root.is_dir():
            raise ToolError("Project folder is not available.")
        settings = r.store.get_settings(project_id)
        verdict = modes.evaluate_command(command, project["mode"], settings["allowedCommands"])
        if verdict["decision"] == "deny":
            raise ToolError(verdict["reason"])
        if verdict["decision"] == "ask" and not confirmed:
            return {"needsConfirmation": True, "command": command, "reason": verdict["reason"]}
        out = []
        result = terminal.run_command(command, root.resolve(), settings["commandTimeoutSec"],
                                      emit=lambda kind, text: out.append({"stream": kind, "text": text}))
        return {"output": out, **result}

    # ---- dashboard, git, jobs, reports, admin settings -----------------------
    @mcp.tool()
    def dashboard() -> dict:
        """Repos (with git info), scheduled jobs, reports, settings."""
        r = rt()
        return {
            "repos": [{**p, "git": gitsync.info(p["path"])} for p in r.store.list_projects()],
            "jobs": [{**j, "nextRun": r.sched.next_run(j["id"])} for j in ops.list_jobs(r.store)],
            "reports": ops.list_reports(r.store),
            "settings": r.settings_view(),
            "scheduler": {"mode": r.sched.mode()},
        }

    @mcp.tool()
    def check_repo(project_id: str) -> dict:
        """Fetch and report new upstream commits now (nothing is pulled)."""
        r = rt()
        p = r.project(project_id)
        remote = gitsync.remote_info(p["path"])
        return {"updates": gitsync.check_updates(p["path"]), "remote": remote,
                "hosting": integrations.summary(remote, force=True)}

    @mcp.tool()
    def create_job(project_id: str, kind: str, schedule: str, email: bool = True) -> dict:
        """Schedule a job. kind: sync|report|audit|watch."""
        r = rt()
        r.project(project_id)
        if kind not in ("sync", "report", "audit", "watch"):
            raise ToolError("kind must be sync, report, audit or watch.")
        try:
            scheduler_mod.parse_schedule(schedule)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        job = ops.add_job(r.store, project_id, kind, schedule.strip().lower(), email)
        r.sched.reconcile()
        return {"job": {**job, "nextRun": r.sched.next_run(job["id"])}}

    @mcp.tool()
    def update_job(job_id: str, enabled: bool | None = None, schedule: str | None = None,
                   email: bool | None = None) -> dict:
        """Change a job's enabled flag, schedule or email flag."""
        r = rt()
        if ops.get_job(r.store, job_id) is None:
            raise ToolError("Job was not found.")
        if schedule is not None:
            try:
                scheduler_mod.parse_schedule(schedule)
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
        job = ops.update_job(r.store, job_id, enabled=enabled,
                             schedule=schedule.strip().lower() if schedule else None, email=email)
        r.sched.reconcile()
        return {"job": {**job, "nextRun": r.sched.next_run(job_id)}}

    @mcp.tool()
    def delete_job(job_id: str) -> dict:
        """Delete a scheduled job."""
        r = rt()
        if not ops.delete_job(r.store, job_id):
            raise ToolError("Job was not found.")
        r.sched.reconcile()
        return {"deleted": job_id}

    @mcp.tool()
    def run_job(job_id: str) -> dict:
        """Run a scheduled job now (background)."""
        r = rt()
        if ops.get_job(r.store, job_id) is None:
            raise ToolError("Job was not found.")
        threading.Thread(target=r.sched.run_job, args=(job_id,), daemon=True).start()
        return {"status": "running"}

    @mcp.tool()
    def generate_report(project_id: str, kind: str) -> dict:
        """Generate a report or audit now (background). kind: report|audit."""
        r = rt()
        r.project(project_id)
        if kind not in ("report", "audit"):
            raise ToolError("kind must be report or audit.")
        threading.Thread(target=r.sched.run_adhoc, args=(project_id, kind), daemon=True).start()
        return {"status": "running"}

    @mcp.tool()
    def get_report_html(report_id: str) -> dict:
        """HTML of a generated report."""
        return {"html": _report_file(rt(), report_id).read_text(encoding="utf-8")}

    @mcp.tool()
    def download_report(report_id: str) -> dict:
        """Copy a report into the Downloads folder."""
        source = _report_file(rt(), report_id)
        project = rt().store.get_project(source.parent.name)
        label = re.sub(r"[^A-Za-z0-9._-]+", "-", project["name"] if project else "repo").strip("-") or "repo"
        folder = Path(os.environ.get("COWORKER_DOWNLOADS_DIR") or Path.home() / "Downloads")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target, n = folder / f"{label}-{source.name}", 1
            while target.exists():
                n += 1
                target = folder / f"{label}-{source.stem}-{n}{source.suffix}"
            shutil.copyfile(source, target)
        except OSError as exc:
            raise ToolError("Could not save into the Downloads folder.") from exc
        return {"path": str(target)}

    @mcp.tool()
    def get_settings() -> dict:
        """Admin/email settings (SMTP password is never returned)."""
        return {"settings": rt().settings_view()}

    @mcp.tool()
    def put_settings(admin_email: str | None = None, smtp_host: str | None = None, smtp_port: int | None = None,
                     smtp_user: str | None = None, smtp_from: str | None = None,
                     smtp_starttls: bool | None = None) -> dict:
        """Update admin/email settings."""
        if admin_email and not _EMAIL.match(admin_email):
            raise ToolError("Enter a valid admin email address.")
        if smtp_port is not None and not 1 <= smtp_port <= 65535:
            raise ToolError("smtp_port must be 1-65535.")
        values = {k: v for k, v in dict(
            admin_email=admin_email, smtp_host=smtp_host, smtp_port=smtp_port, smtp_user=smtp_user,
            smtp_from=smtp_from, smtp_starttls=smtp_starttls).items() if v is not None}
        if "smtp_starttls" in values:
            values["smtp_starttls"] = "true" if values["smtp_starttls"] else "false"
        r = rt()
        ops.put_settings(r.store, values)
        return {"settings": r.settings_view()}

    return mcp


def main():
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
