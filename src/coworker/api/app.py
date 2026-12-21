import json
import logging
import re
from contextlib import asynccontextmanager
import os
import shutil
import subprocess
import uuid
from queue import Queue
from threading import Thread
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from coworker import agent_library, agent_rag, agents, ask, gitsync, indexer, mailer, team
from coworker import indexing, integrations, modes, terminal
from coworker.activity import collectors as activity_collectors
from coworker.activity import router as activity_router
from coworker.activity import store as activity
from coworker.activity.redact import is_clean
from coworker.approvals import Broker
from coworker import scheduler as scheduler_mod
from coworker.storage import ops
from coworker.cli import (
    CLIError,
    CLIUnavailableError,
    public_error_message,
)
from coworker.storage.sqlite import Store

logger = logging.getLogger(__name__)


class RegisterProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    path: str = Field(min_length=1, max_length=4096)


class CreateChatRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)


class MessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    agent_id: str | None = Field(default=None, alias="agentId", max_length=300)

    model_config = {"populate_by_name": True}


class CreateAgentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    prompt: str = Field(min_length=1, max_length=20000)


class TerminalRequest(BaseModel):
    command: str = Field(min_length=1, max_length=modes.MAX_COMMAND_CHARS)
    confirmed: bool = False


class ApprovalDecision(BaseModel):
    decision: str = Field(pattern="^(allow|deny)$")
    remember: bool = False


def _with_instructions(persona, settings):
    text = (settings.get("instructions") or "").strip()
    if not text:
        return persona
    block = f"Project instructions from the user (follow them):\n{text}"
    return f"{persona}\n\n{block}" if persona else block


class OpenFileRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    line: int | None = Field(default=None, ge=1)


class JobRequest(BaseModel):
    project_id: str = Field(alias="projectId", min_length=1, max_length=100)
    kind: str = Field(pattern="^(sync|report|audit|watch)$")
    schedule: str = Field(min_length=1, max_length=40)
    email: bool = True

    model_config = {"populate_by_name": True}


class JobPatch(BaseModel):
    enabled: bool | None = None
    schedule: str | None = Field(default=None, max_length=40)
    email: bool | None = None


class AdhocRequest(BaseModel):
    project_id: str = Field(alias="projectId", min_length=1, max_length=100)
    kind: str = Field(pattern="^(report|audit)$")

    model_config = {"populate_by_name": True}


class SettingsRequest(BaseModel):
    admin_email: str | None = Field(default=None, max_length=254)
    smtp_host: str | None = Field(default=None, max_length=253)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_user: str | None = Field(default=None, max_length=254)
    smtp_from: str | None = Field(default=None, max_length=254)
    smtp_starttls: bool | None = None


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

AGENT_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write")


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _activity(event):
    """Reduce a Claude stream-json event to a UI activity item, or None."""
    if event.get("type") == "stream_event":
        delta = (event.get("event") or {}).get("delta") or {}
        if delta.get("type") == "text_delta" and delta.get("text"):
            return "text", {"text": delta["text"]}
    if event.get("type") == "assistant":
        for block in (event.get("message") or {}).get("content") or []:
            if block.get("type") == "tool_use":
                args = block.get("input") or {}
                target = args.get("file_path") or args.get("path") or args.get("pattern")
                return "tool", {"tool": block.get("name"), "target": target}
    return None


def create_app(*, store=None, data_dir=None, indexer_module=None, answerer=None, team_runner=None, run_scheduler=None):
    store = store or Store()
    ops.ensure_tables(store)
    activity.ensure_tables(store)
    data_dir = Path(data_dir) if data_dir else store.data_dir
    indexer_module = indexer_module or indexer
    answerer = answerer or ask.answer_scoped

    if run_scheduler is None:
        run_scheduler = os.environ.get("COWORKER_SCHEDULER", "1") != "0"
    sched = scheduler_mod.Scheduler(store, data_dir, reindex=lambda pid: _reindex(pid))
    collectors = activity_collectors.CollectorService(store)

    @asynccontextmanager
    async def lifespan(_app):
        if run_scheduler:
            sched.start()
            collectors.start()
            Thread(
                target=indexing.resume_interrupted,
                args=(store, app.state.indexer, app.state.data_dir),
                daemon=True,
            ).start()
        yield
        collectors.stop()
        sched.shutdown()

    app = FastAPI(title="Coworker Local API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "tauri://localhost",
            "http://tauri.localhost",
        ],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    app.state.store = store
    app.state.data_dir = data_dir
    app.state.indexer = indexer_module
    app.state.answerer = answerer
    app.state.scheduler = sched
    app.state.collectors = collectors
    app.state.team = team_runner or team.answer_team
    app.state.runs = {}
    broker = app.state.broker = Broker()
    app.include_router(activity_router.build_router())

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        del request
        code = {
            400: "bad_request",
            404: "not_found",
            409: "conflict",
            422: "validation_error",
            503: "service_unavailable",
        }.get(exc.status_code, "request_failed")
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": code,
                    "message": str(exc.detail),
                    "details": None,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        del request
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request did not match the expected schema.",
                    "details": exc.errors(),
                }
            },
        )

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/folder-picker")
    def pick_folder():
        """Development-only native picker fallback; packaged Tauri uses its dialog plugin."""
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askdirectory(parent=root, title="Add a local project folder")
            root.destroy()
        except Exception as exc:
            logger.exception("Could not open the native folder picker")
            raise HTTPException(503, "The local folder picker is unavailable.") from exc
        return {"path": path or None}

    @app.get("/api/projects")
    def list_projects():
        indexing.reconcile_stuck(store, app.state.data_dir)
        return {"projects": store.list_projects()}

    @app.post("/api/projects", status_code=201)
    def register_project(body: RegisterProjectRequest):
        try:
            folder = Path(body.path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise HTTPException(400, "Selected project folder does not exist.") from exc
        if not folder.is_dir():
            raise HTTPException(400, "Selected project path must be a folder.")
        name = body.name.strip() or folder.name or str(folder)
        try:
            project = store.add_project(str(uuid.uuid4()), name, str(folder))
        except Exception as exc:
            # Keep sqlite uniqueness errors distinct from unexpected storage failures.
            if "UNIQUE constraint failed" in str(exc):
                raise HTTPException(409, "This folder is already registered.") from exc
            raise
        return {"project": project}

    def index_registered_project(project_id, job_id):
        indexing.run_index(store, app.state.indexer, app.state.data_dir, project_id)

    def _reindex(project_id):
        indexing.start_if_idle(store, app.state.indexer, app.state.data_dir, project_id)

    @app.post("/api/projects/{project_id}/index", status_code=202)
    def start_index(project_id: str, background_tasks: BackgroundTasks):
        indexing.reconcile_stuck(store, app.state.data_dir)
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        if project["indexStatus"] == "indexing":
            raise HTTPException(409, "Indexing is already running for this project.")
        job_id = str(uuid.uuid4())
        if not store.try_start_indexing(project_id):
            raise HTTPException(409, "Indexing is already running for this project.")
        background_tasks.add_task(index_registered_project, project_id, job_id)
        return {"jobId": job_id, "status": "indexing"}

    def _persona(agent_id, question=""):
        """System preamble for one agent: whole prompt if small, else core + relevant chunks."""
        if not agent_id:
            return None
        by_id = {a["id"]: a for a in agent_library.list_agents(app.state.data_dir)}
        agent = by_id.get(agent_id)
        if agent is None:
            raise HTTPException(404, "Agent was not found.")
        return agent_rag.build_persona(app.state.data_dir, agent, by_id, question)

    def _warm_agent_library():
        try:
            n = agent_rag.ensure_indexed(
                app.state.data_dir, agent_library.list_agents(app.state.data_dir)
            )
            logger.info("Agent library indexed (%d agent(s) updated)", n)
        except Exception:
            logger.exception("Agent library indexing failed; keyword retrieval will be used")

    @app.post("/api/agents/warmup", status_code=202)
    def warm_agents(background_tasks: BackgroundTasks):
        background_tasks.add_task(_warm_agent_library)
        return {"status": "indexing"}

    @app.get("/api/agents")
    def list_agent_library():
        return {"agents": [agent_library.public(a) for a in agent_library.list_agents(app.state.data_dir)]}

    @app.post("/api/agents", status_code=201)
    def create_custom_agent(body: CreateAgentRequest):
        try:
            agent = agent_library.create_agent(
                app.state.data_dir, body.name.strip(), body.description.strip(), body.prompt
            )
        except FileExistsError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"agent": agent_library.public(agent)}

    @app.delete("/api/agents/{agent_id:path}")
    def delete_custom_agent(agent_id: str):
        try:
            removed = agent_library.delete_agent(app.state.data_dir, agent_id)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        if not removed:
            raise HTTPException(404, "Agent was not found.")
        return {"deleted": agent_id}

    @app.get("/api/projects/{project_id}/index-status")
    def index_status(project_id: str):
        indexing.reconcile_stuck(store, app.state.data_dir)
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        return {
            "status": project["indexStatus"],
            "indexed": project["indexed"],
            "skipped": project["skipped"],
            "removed": project["removed"],
            "error": project["indexError"],
            "progress": project["progress"],
        }

    @app.post("/api/projects/{project_id}/agents/review")
    async def review_project(project_id: str):
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        try:
            from starlette.concurrency import run_in_threadpool

            report = await run_in_threadpool(
                agents.review_project_with_agents,
                project["path"],
                project["name"],
            )
        except CLIError as exc:
            logger.exception("Project review CLI failed for project %s", project_id)
            raise HTTPException(503, public_error_message(exc)) from exc
        except Exception as exc:
            logger.exception("Project agents failed for project %s", project_id)
            raise HTTPException(500, "Project review failed; check the service log for details.") from exc
        return {"report": report}

    @app.get("/api/projects/{project_id}/chats")
    def list_chats(project_id: str):
        if store.get_project(project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        return {"chats": store.list_chats(project_id)}

    @app.post("/api/projects/{project_id}/chats", status_code=201)
    def create_chat(project_id: str, body: CreateChatRequest):
        if store.get_project(project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        chat_id = str(uuid.uuid4())
        return {
            "chat": store.add_chat(
                chat_id, project_id, (body.title or "New chat").strip() or "New chat"
            )
        }

    @app.get("/api/projects/{project_id}/chats/{chat_id}/messages")
    def list_messages(project_id: str, chat_id: str):
        if store.get_chat(project_id, chat_id) is None:
            raise HTTPException(404, "Chat was not found in this project.")
        return {"messages": store.list_messages(chat_id)}

    @app.post(
        "/api/projects/{project_id}/chats/{chat_id}/messages", status_code=201
    )
    async def send_message(project_id: str, chat_id: str, body: MessageRequest):
        project = store.get_project(project_id)
        chat = store.get_chat(project_id, chat_id)
        if project is None or chat is None:
            raise HTTPException(404, "Chat was not found in this registered project.")
        history = store.list_messages(chat_id)
        activity.record_event(store, "coworker", "chat_message", {"text": body.content.strip(), "replayable": is_clean(body.content.strip())}, project_id)
        metadata = {
            "id": project["id"],
            "name": project["name"],
            "registeredPath": project["path"],
            "indexStatus": project["indexStatus"],
        }
        from starlette.concurrency import run_in_threadpool

        settings = store.get_settings(project_id)
        persona = _with_instructions(
            await run_in_threadpool(_persona, body.agent_id or settings["defaultAgentId"], body.content),
            settings,
        )
        extra = {"system_prompt": persona} if persona else {}
        try:
            from starlette.concurrency import run_in_threadpool

            result = await run_in_threadpool(
                app.state.answerer,
                body.content,
                project_id=project_id,
                project_context=metadata,
                data_dir=app.state.data_dir,
                conversation_history=history,
                **extra,
            )
        except CLIUnavailableError as exc:
            logger.exception("No usable local CLI could answer this request")
            raise HTTPException(503, public_error_message(exc)) from exc
        except CLIError as exc:
            logger.exception("All available local AI CLIs failed")
            raise HTTPException(503, public_error_message(exc)) from exc
        except Exception as exc:
            logger.exception("Answer generation failed")
            raise HTTPException(503, "Could not generate an answer; please retry.") from exc

        title = " ".join(body.content.split())
        if chat["title"] == "New chat":
            store.title_chat_if_default(chat_id, title[:57] + ("…" if len(title) > 57 else ""))
        user_message_id = str(uuid.uuid4())
        store.add_message(user_message_id, chat_id, "user", body.content)
        answer_id = str(uuid.uuid4())
        store.add_message(
            answer_id,
            chat_id,
            "assistant",
            result["answer"],
            sources=result["sources"],
        )
        persisted_message = store.list_messages(chat_id)[-1]
        return {
            "message": {
                "id": answer_id,
                "role": "assistant",
                "content": result["answer"],
                "sources": result["sources"],
                "createdAt": persisted_message["createdAt"],
            },
            "answer": result["answer"],
            "sources": result["sources"],
            "projectContext": metadata,
        }

    def _resolve_in_project(project, raw):
        root = Path(project["path"]).resolve(strict=True)
        candidate = Path(raw)
        candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if root != candidate and root not in candidate.parents:
            raise HTTPException(400, "Path is outside the registered project.")
        return candidate

    @app.post("/api/projects/{project_id}/open")
    def open_in_editor(project_id: str, body: OpenFileRequest):
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        target = _resolve_in_project(project, body.path)
        if not target.exists():
            raise HTTPException(404, "File was not found.")
        code = shutil.which("code")
        try:
            if code:
                goto = f"{target}:{body.line}" if body.line else str(target)
                subprocess.Popen([code, "-g", goto], shell=(os.name == "nt"))
            elif os.name == "nt":
                os.startfile(str(target))  # noqa: S606 - user-initiated, path validated
            else:
                raise HTTPException(501, "No editor available to open this file.")
        except OSError as exc:
            raise HTTPException(500, "Could not launch the editor.") from exc
        return {"opened": str(target)}

    # ---- dashboard: repos, schedules, reports, admin email -------------------
    def _settings_view():
        values = ops.get_settings(store)
        return {
            "adminEmail": values.get("admin_email", ""),
            "smtpHost": values.get("smtp_host", ""),
            "smtpPort": int(values.get("smtp_port") or 587),
            "smtpUser": values.get("smtp_user", ""),
            "smtpFrom": values.get("smtp_from", ""),
            "smtpStarttls": values.get("smtp_starttls", "true") != "false",
            "smtpPasswordSet": bool(os.environ.get("COWORKER_SMTP_PASSWORD")),
            "emailConfigured": mailer.configured(values),
        }

    @app.get("/api/dashboard")
    def dashboard():
        jobs = [{**j, "nextRun": sched.next_run(j["id"])} for j in ops.list_jobs(store)]
        repos = [{**p, "git": gitsync.info(p["path"])} for p in store.list_projects()]
        return {
            "repos": repos,
            "jobs": jobs,
            "reports": ops.list_reports(store),
            "settings": _settings_view(),
            "scheduler": {"mode": sched.mode()},
        }

    @app.get("/api/dashboard/remote")
    def dashboard_remote():
        """Provider info per repo (network, cached) — loaded lazily after the main dashboard."""
        out = {}
        for p in store.list_projects():
            remote = gitsync.remote_info(p["path"])
            out[p["id"]] = {"remote": remote, "hosting": integrations.summary(remote)}
        return {"remotes": out}

    @app.post("/api/repos/{project_id}/check")
    def check_repo(project_id: str):
        """Fetch and report new upstream commits right now (nothing is pulled)."""
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        remote = gitsync.remote_info(project["path"])
        return {
            "updates": gitsync.check_updates(project["path"]),
            "remote": remote,
            "hosting": integrations.summary(remote, force=True),
        }

    @app.post("/api/jobs", status_code=201)
    def create_job(body: JobRequest):
        if store.get_project(body.project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        try:
            scheduler_mod.parse_schedule(body.schedule)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        job = ops.add_job(store, body.project_id, body.kind, body.schedule.strip().lower(), body.email)
        sched.reconcile()
        return {"job": {**job, "nextRun": sched.next_run(job["id"])}}

    @app.patch("/api/jobs/{job_id}")
    def patch_job(job_id: str, body: JobPatch):
        if ops.get_job(store, job_id) is None:
            raise HTTPException(404, "Job was not found.")
        if body.schedule is not None:
            try:
                scheduler_mod.parse_schedule(body.schedule)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        job = ops.update_job(
            store, job_id, enabled=body.enabled,
            schedule=body.schedule.strip().lower() if body.schedule else None, email=body.email,
        )
        sched.reconcile()
        return {"job": {**job, "nextRun": sched.next_run(job_id)}}

    @app.delete("/api/jobs/{job_id}")
    def remove_job(job_id: str):
        if not ops.delete_job(store, job_id):
            raise HTTPException(404, "Job was not found.")
        sched.reconcile()
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/run", status_code=202)
    def run_job_now(job_id: str, background_tasks: BackgroundTasks):
        if ops.get_job(store, job_id) is None:
            raise HTTPException(404, "Job was not found.")
        background_tasks.add_task(sched.run_job, job_id)
        return {"status": "running"}

    @app.post("/api/reports", status_code=202)
    def generate_report(body: AdhocRequest, background_tasks: BackgroundTasks):
        if store.get_project(body.project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        background_tasks.add_task(sched.run_adhoc, body.project_id, body.kind)
        return {"status": "running"}

    @app.get("/api/reports/{report_id}/html")
    def report_html(report_id: str):
        path = ops.report_path(store, report_id)
        reports_root = (Path(app.state.data_dir) / "reports").resolve()
        if not path or reports_root not in Path(path).resolve().parents or not Path(path).is_file():
            raise HTTPException(404, "Report was not found.")
        return HTMLResponse(
            Path(path).read_text(encoding="utf-8"),
            headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"},
        )

    @app.post("/api/reports/{report_id}/download")
    def download_report(report_id: str):
        """Copy a report into the user's Downloads folder (the desktop webview cannot save blobs)."""
        path = ops.report_path(store, report_id)
        reports_root = (Path(app.state.data_dir) / "reports").resolve()
        if not path or reports_root not in Path(path).resolve().parents or not Path(path).is_file():
            raise HTTPException(404, "Report was not found.")
        source = Path(path).resolve()
        project = store.get_project(source.parent.name)
        label = re.sub(r"[^A-Za-z0-9._-]+", "-", project["name"] if project else "repo").strip("-") or "repo"
        folder = Path(os.environ.get("COWORKER_DOWNLOADS_DIR") or Path.home() / "Downloads")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{label}-{source.name}"
            counter = 1
            while target.exists():
                counter += 1
                target = folder / f"{label}-{source.stem}-{counter}{source.suffix}"
            shutil.copyfile(source, target)
        except OSError as exc:
            raise HTTPException(500, "Could not save into the Downloads folder.") from exc
        return {"path": str(target)}

    @app.get("/api/settings")
    def get_settings():
        return {"settings": _settings_view()}

    @app.put("/api/settings")
    def put_settings(body: SettingsRequest):
        if body.admin_email and not _EMAIL.match(body.admin_email):
            raise HTTPException(422, "Enter a valid admin email address.")
        values = body.model_dump(exclude_none=True)
        if "smtp_starttls" in values:
            values["smtp_starttls"] = "true" if values["smtp_starttls"] else "false"
        ops.put_settings(store, values)
        return {"settings": _settings_view()}

    @app.post("/api/projects/{project_id}/chats/{chat_id}/team", status_code=201)
    async def team_message(project_id: str, chat_id: str, body: MessageRequest):
        """Route to the best specialist agents, run them in parallel (read-only), synthesize."""
        from starlette.concurrency import run_in_threadpool

        project = store.get_project(project_id)
        chat = store.get_chat(project_id, chat_id)
        if project is None or chat is None:
            raise HTTPException(404, "Chat was not found in this registered project.")
        metadata = {
            "id": project["id"],
            "name": project["name"],
            "registeredPath": project["path"],
            "indexStatus": project["indexStatus"],
        }
        try:
            result = await run_in_threadpool(
                app.state.team,
                body.content,
                project_id=project_id,
                project_context=metadata,
                data_dir=app.state.data_dir,
                conversation_history=store.list_messages(chat_id),
            )
        except (CLIUnavailableError, CLIError) as exc:
            logger.exception("Team run failed")
            raise HTTPException(503, public_error_message(exc)) from exc
        except Exception as exc:
            logger.exception("Team run failed")
            raise HTTPException(503, "The agent team could not answer; please retry.") from exc

        title = " ".join(body.content.split())
        if chat["title"] == "New chat":
            store.title_chat_if_default(chat_id, title[:57] + ("…" if len(title) > 57 else ""))
        store.add_message(str(uuid.uuid4()), chat_id, "user", body.content)
        answer_id = str(uuid.uuid4())
        store.add_message(answer_id, chat_id, "assistant", result["answer"], sources=result["sources"])
        persisted = store.list_messages(chat_id)[-1]
        return {
            "message": {
                "id": answer_id,
                "role": "assistant",
                "content": result["answer"],
                "sources": result["sources"],
                "createdAt": persisted["createdAt"],
            },
            "answer": result["answer"],
            "agents": result.get("agents", []),
        }

    @app.post("/api/projects/{project_id}/chats/{chat_id}/agent")
    async def agent_message(request: Request, project_id: str, chat_id: str, body: MessageRequest):
        project = store.get_project(project_id)
        chat = store.get_chat(project_id, chat_id)
        if project is None or chat is None:
            raise HTTPException(404, "Chat was not found in this registered project.")
        mode = project["mode"]
        if mode == "read":
            raise HTTPException(
                403, "This project is in Read-only mode. Change the project mode to let the agent edit files or run commands."
            )
        settings = store.get_settings(project_id)
        root = Path(project["path"])
        if not root.is_dir():
            raise HTTPException(400, "Project folder is not available.")
        root = root.resolve()
        history = store.list_messages(chat_id)
        from starlette.concurrency import run_in_threadpool

        persona = _with_instructions(
            await run_in_threadpool(_persona, body.agent_id or settings["defaultAgentId"], body.content),
            settings,
        )
        prompt = ask.build_agent_prompt(body.content, project, history, system_prompt=persona)

        if chat["title"] == "New chat":
            title = " ".join(body.content.split())
            store.title_chat_if_default(chat_id, title[:57] + ("…" if len(title) > 57 else ""))
        store.add_message(str(uuid.uuid4()), chat_id, "user", body.content)

        queue: Queue = Queue()
        run_kwargs = {}
        token = None
        if modes.can_run(mode):
            token = uuid.uuid4().hex
            app.state.runs[token] = {"projectId": project_id, "queue": queue}
            url = f"{str(request.base_url).rstrip('/')}/mcp/{token}"
            run_kwargs = {
                "mcp_config": json.dumps({"mcpServers": {"coworker-permissions": {"type": "http", "url": url}}}),
                "permission_prompt_tool": "mcp__coworker-permissions__approve",
            }

        def work():
            from coworker.cli.claude import Claude

            try:
                result = Claude().ask_claude(
                    prompt,
                    allowed_tools=modes.agent_tools(mode),
                    stream=True,
                    timeout=900,
                    project_root=root,
                    permission_mode="acceptEdits",
                    on_event=lambda e: (a := _activity(e)) and queue.put(a),
                    **run_kwargs,
                )
                queue.put(("done", result))
            except Exception as exc:  # surfaced to the UI as an error event
                logger.exception("Agent run failed")
                queue.put(("error", {"message": public_error_message(exc)}))
            finally:
                if token:
                    app.state.runs.pop(token, None)
                queue.put(None)

        Thread(target=work, daemon=True).start()

        async def stream():
            from starlette.concurrency import run_in_threadpool

            while True:
                item = await run_in_threadpool(queue.get)
                if item is None:
                    return
                kind, data = item
                if kind == "done":
                    text = str(data.get("result") or "").strip() or "(No response.)"
                    message_id = str(uuid.uuid4())
                    store.add_message(message_id, chat_id, "assistant", text, sources=[])
                    yield _sse("done", {"messageId": message_id, "answer": text})
                else:
                    yield _sse(kind, data)

        return StreamingResponse(stream(), media_type="text/event-stream")

    # ---- project settings, terminal, approvals ------------------------------------------

    @app.get("/api/modes")
    def list_modes():
        return {"modes": modes.MODE_INFO}

    @app.get("/api/projects/{project_id}/settings")
    def get_project_settings(project_id: str):
        if store.get_project(project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        return {"settings": store.get_settings(project_id)}

    @app.put("/api/projects/{project_id}/settings")
    def put_project_settings(project_id: str, body: dict):
        if store.get_project(project_id) is None:
            raise HTTPException(404, "Registered project was not found.")
        try:
            values = modes.validate_settings(body)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"settings": store.put_settings(project_id, values)}

    @app.post("/api/projects/{project_id}/terminal/run")
    def terminal_run(project_id: str, body: TerminalRequest):
        project = store.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Registered project was not found.")
        root = Path(project["path"])
        if not root.is_dir():
            raise HTTPException(400, "Project folder is not available.")
        settings = store.get_settings(project_id)
        verdict = modes.evaluate_command(body.command, project["mode"], settings["allowedCommands"])
        if verdict["decision"] == "deny":
            raise HTTPException(403, verdict["reason"])
        if verdict["decision"] == "ask" and not body.confirmed:
            return JSONResponse(
                {"needsConfirmation": True, "command": body.command, "reason": verdict["reason"]}, status_code=409
            )
        timeout = settings["commandTimeoutSec"]
        activity.record_event(store, "coworker", "terminal_command", {"command": body.command.strip(), "replayable": is_clean(body.command.strip())}, project_id)
        queue: Queue = Queue()

        def work():
            try:
                result = terminal.run_command(
                    body.command, root.resolve(), timeout, emit=lambda kind, text: queue.put((kind, {"text": text}))
                )
                queue.put(("exit", result))
            except Exception:
                logger.exception("Terminal command failed to run")
                queue.put(("exit", {"exitCode": -1, "timedOut": False, "truncated": False, "durationMs": 0}))
            finally:
                queue.put(None)

        Thread(target=work, daemon=True).start()
        logger.info("Terminal command run in project %s (%s)", project_id, verdict["decision"])

        async def stream():
            from starlette.concurrency import run_in_threadpool

            while True:
                item = await run_in_threadpool(queue.get)
                if item is None:
                    return
                yield _sse(*item)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/api/projects/{project_id}/approvals")
    def list_approvals(project_id: str):
        return {"approvals": broker.pending(project_id)}

    @app.post("/api/approvals/{approval_id}")
    def decide_approval(approval_id: str, body: ApprovalDecision):
        item = broker.decide(approval_id, body.decision, body.remember)
        if item is None:
            raise HTTPException(404, "This approval is no longer pending.")
        return {"approval": item, "decision": body.decision}

    def _mcp_result(request_id, result):
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _approve_tool(run, arguments):
        """Decide one Claude permission prompt. Only Bash is ever approvable here."""
        tool = arguments.get("tool_name")
        tool_input = arguments.get("input") or {}
        if tool != "Bash":
            return {"behavior": "deny", "message": f"{tool} is not permitted in this project mode."}
        command = str(tool_input.get("command") or "")
        project_id = run["projectId"]
        project = store.get_project(project_id)
        if project is None:
            return {"behavior": "deny", "message": "Project no longer exists."}
        settings = store.get_settings(project_id)
        verdict = modes.evaluate_command(command, project["mode"], settings["allowedCommands"])
        if verdict["decision"] == "deny":
            return {"behavior": "deny", "message": verdict["reason"]}
        if verdict["decision"] == "allow":
            return {"behavior": "allow", "updatedInput": tool_input}
        item = broker.request(
            project_id, command, verdict["reason"], notify=lambda info: run["queue"].put(("approval", info))
        )
        decision = broker.wait(item)
        if decision != "allow":
            return {"behavior": "deny", "message": "The user declined to run this command."}
        if item["remember"]:
            try:
                cleaned = modes.validate_settings({"allowedCommands": [*settings["allowedCommands"], command]})
                store.put_settings(project_id, cleaned)
            except ValueError:
                pass  # too broad or has operators: allow this once, don't remember
        return {"behavior": "allow", "updatedInput": tool_input}

    @app.post("/mcp/{token}")
    def mcp_endpoint(token: str, body: dict):
        run = app.state.runs.get(token)
        if run is None:
            raise HTTPException(404, "Unknown run.")
        method, request_id = body.get("method"), body.get("id")
        if request_id is None:  # notification
            return Response(status_code=202)
        if method == "initialize":
            return _mcp_result(request_id, {
                "protocolVersion": (body.get("params") or {}).get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "coworker-permissions", "version": "1"},
            })
        if method == "tools/list":
            return _mcp_result(request_id, {"tools": [{
                "name": "approve",
                "description": "Ask the user whether a tool call may run.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "tool_name": {"type": "string"},
                        "input": {"type": "object"},
                        "tool_use_id": {"type": "string"},
                    },
                    "required": ["tool_name", "input"],
                },
            }]})
        if method == "tools/call":
            params = body.get("params") or {}
            if params.get("name") != "approve":
                return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": "Unknown tool"}}
            decision = _approve_tool(run, params.get("arguments") or {})
            return _mcp_result(request_id, {"content": [{"type": "text", "text": json.dumps(decision)}]})
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}}

    return app


app = create_app()
