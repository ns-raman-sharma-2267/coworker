"""HTTP API for Teach mode: flags, sessions and the consent log."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import flags, replay
from . import store as sessions


class StartRequest(BaseModel):
    label: str = Field(default="", max_length=120)
    project_id: str | None = Field(default=None, alias="projectId", max_length=64)

    model_config = {"populate_by_name": True}


class SaveRequest(BaseModel):
    label: str | None = Field(default=None, max_length=120)


class NoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)


UI_EVENT_KINDS = ("project_opened", "view_opened")


class UiEventRequest(BaseModel):
    kind: str
    name: str = Field(default="", max_length=160)
    project_id: str | None = Field(default=None, alias="projectId", max_length=64)

    model_config = {"populate_by_name": True}


class ReplayLogRequest(BaseModel):
    ran: int = Field(ge=0, le=10000)
    failed: int = Field(ge=0, le=10000)
    skipped: int = Field(ge=0, le=10000)
    stopped: bool = False


class FlagsRequest(BaseModel):
    flags: dict[str, bool]


def build_router():
    router = APIRouter(prefix="/api/activity")

    def st(request: Request):
        return request.app.state.store

    def guard(call):
        try:
            return call()
        except sessions.ActivityError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    @router.get("/flags")
    def get_flags(request: Request):
        return {"flags": flags.describe(st(request))}

    @router.put("/flags")
    def put_flags(request: Request, body: FlagsRequest):
        try:
            changed = flags.set_flags(st(request), body.flags)
        except flags.FlagError as exc:
            raise HTTPException(422, str(exc)) from exc
        for key in changed:
            sessions.log_consent(st(request), "flag_changed", f"{key}={flags.is_enabled(st(request), key)}")
        return {"flags": flags.describe(st(request))}

    @router.get("/current")
    def current(request: Request):
        return {"session": sessions.current(st(request))}

    @router.post("/sessions/start", status_code=201)
    def start(request: Request, body: StartRequest):
        return {"session": guard(lambda: sessions.start(st(request), body.label, body.project_id))}

    @router.post("/sessions/{session_id}/pause")
    def pause(request: Request, session_id: str):
        return {"session": guard(lambda: sessions.pause(st(request), session_id))}

    @router.post("/sessions/{session_id}/resume")
    def resume(request: Request, session_id: str):
        return {"session": guard(lambda: sessions.resume(st(request), session_id))}

    @router.post("/sessions/{session_id}/stop")
    def stop(request: Request, session_id: str):
        return {"session": guard(lambda: sessions.stop(st(request), session_id))}

    @router.post("/sessions/{session_id}/save")
    def save(request: Request, session_id: str, body: SaveRequest):
        return {"session": guard(lambda: sessions.save(st(request), session_id, body.label))}

    @router.post("/sessions/{session_id}/note", status_code=201)
    def note(request: Request, session_id: str, body: NoteRequest):
        def run():
            active = sessions.current(st(request))
            if not active or active["id"] != session_id or active["status"] != "recording":
                raise sessions.ActivityError("Notes can only be added to a recording session.")
            sessions.record_event(st(request), "user", "note", {"text": body.text})
            return sessions.get_session(st(request), session_id)
        return {"session": guard(run)}

    @router.post("/events", status_code=202)
    def ui_event(request: Request, body: UiEventRequest):
        """Steps the app itself knows about (opened a project, a view). Ignored unless recording."""
        if body.kind not in UI_EVENT_KINDS:
            raise HTTPException(422, "Unknown event kind.")
        recorded = sessions.record_event(st(request), "coworker", body.kind, {"name": body.name}, body.project_id)
        return {"recorded": recorded}

    @router.get("/sessions/{session_id}/replay-plan")
    def replay_plan(request: Request, session_id: str):
        return {"plan": guard(lambda: replay.build_plan(st(request), session_id))}

    @router.post("/sessions/{session_id}/replay-log")
    def replay_log(request: Request, session_id: str, body: ReplayLogRequest):
        """The UI reports how a replay went so it shows in the consent log."""
        guard(lambda: sessions.get_session(st(request), session_id))
        outcome = "stopped early" if body.stopped else "finished"
        sessions.log_consent(
            st(request), "replay_run", f"{outcome}: {body.ran} ran, {body.failed} failed, {body.skipped} skipped"
        )
        return {"ok": True}

    @router.get("/sessions")
    def list_sessions(request: Request):
        return {"sessions": sessions.list_sessions(st(request))}

    @router.get("/sessions/{session_id}")
    def get_session(request: Request, session_id: str):
        return {"session": guard(lambda: sessions.get_session(st(request), session_id))}

    @router.delete("/sessions/{session_id}/events/{event_id}")
    def delete_event(request: Request, session_id: str, event_id: str):
        guard(lambda: sessions.delete_event(st(request), session_id, event_id))
        return {"ok": True}

    @router.delete("/sessions/{session_id}")
    def delete_session(request: Request, session_id: str):
        guard(lambda: sessions.delete(st(request), session_id))
        return {"ok": True}

    @router.delete("/sessions")
    def forget_all(request: Request, confirm: bool = False):
        if not confirm:
            raise HTTPException(400, "Pass confirm=true to delete all recorded sessions.")
        return {"deleted": sessions.forget_all(st(request))}

    @router.get("/consent")
    def consent(request: Request):
        return {"entries": sessions.list_consent(st(request))}

    return router
