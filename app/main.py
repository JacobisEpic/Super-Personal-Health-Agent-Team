import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event as StopEvent, Thread
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .fixtures import pollen
from .domain import Action, Advance, Approval, Chat, Confirmation, Event, Reset, Review
from .model import LiveModel, MockModel
from .service import Service
from .store import PROFILES, connect, now, one, profile, rows, scoped
from .workflow import evidence_current, task_detail

STATIC = Path(__file__).parent / "static"
Limit = Annotated[int, Query(ge=1, le=100)]


def create_app(path=None, provider=None, demo=None, interval=None):
    demo = (os.getenv("DEMO_MODE") or "true").lower() == "true" if demo is None else demo
    mode = os.getenv("LLM_MODE") or "mock"
    if mode not in {"mock", "live"}:
        raise ValueError("LLM_MODE must be mock or live")
    model = provider or (LiveModel() if mode == "live" else MockModel())
    path = path or Path(".runtime") / ("synthetic-demo.sqlite3" if demo else "synthetic-wall.sqlite3")
    interval = float(os.getenv("WORKER_INTERVAL") or "2") if interval is None else interval
    if not 0.05 <= interval <= 3600:
        raise ValueError("Worker interval must be between 0.05 and 3600 seconds")
    worker_error = None

    @asynccontextmanager
    async def lifespan(app):
        nonlocal worker_error
        service = app.state.service = Service(path, model, demo)
        stopping = StopEvent()

        def work():
            nonlocal worker_error
            while not stopping.wait(interval):
                try:
                    service.tick()
                    worker_error = None
                except Exception as exc:
                    worker_error = type(exc).__name__
                    logging.getLogger(__name__).error("Worker tick failed (%s)", worker_error)

        thread = app.state.worker = Thread(target=work, name="continuum-review", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stopping.set()
            thread.join()

    app = FastAPI(title="Continuum synthetic care agent", version="1.0", lifespan=lifespan)
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type"])

    def require_demo():
        if not demo:
            raise HTTPException(404, "Demo controls are disabled")

    @app.get("/health")
    def health():
        return {"status": "degraded" if worker_error or not model.configured else "ok", "llm_mode": model.mode,
                "configured": model.configured, "worker_running": app.state.worker.is_alive(), "worker_error": worker_error,
                "demo_mode": demo}

    @app.get("/v1/profiles")
    def profiles():
        with connect(path) as db:
            return [profile(db, pid) for pid in PROFILES]

    @app.post("/v1/events")
    def ingest(event: Event):
        return app.state.service.ingest(event)

    @app.post("/v1/profiles/{pid}/chat")
    def chat(pid: str, body: Chat):
        return app.state.service.chat(pid, body)

    @app.get("/v1/profiles/{pid}/messages")
    def messages(pid: str, limit: Limit = 40):
        with connect(path) as db:
            profile(db, pid)
            return rows(db, "SELECT * FROM messages WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))[::-1]

    @app.get("/v1/profiles/{pid}/sources")
    def sources(pid: str, source_type: Literal["ehr", "patient", "environment", "mock_provider"] | None = None,
                limit: Limit = 40):
        with connect(path) as db:
            profile(db, pid)
            return rows(db, """SELECT * FROM sources WHERE profile_id=? AND (? IS NULL OR source_type=?)
                        ORDER BY occurred_at DESC,rowid DESC LIMIT ?""", (pid, source_type, source_type, limit))

    @app.get("/v1/profiles/{pid}/sources/{sid}")
    def source(pid: str, sid: str):
        with connect(path) as db:
            profile(db, pid)
            return scoped(db, "sources", pid, sid)

    @app.get("/v1/profiles/{pid}/memory")
    def memory(pid: str, kind: Literal["clinical", "episodic", "semantic"] | None = None,
               status: Literal["active", "superseded", "all"] = "active", limit: Limit = 40):
        with connect(path) as db:
            profile(db, pid)
            return rows(db, """SELECT * FROM memory WHERE profile_id=? AND (? IS NULL OR kind=?)
                            AND (?='all' OR status=?) ORDER BY observed_at DESC,rowid DESC LIMIT ?""",
                        (pid, kind, kind, status, status, limit))

    @app.get("/v1/profiles/{pid}/timeline")
    def timeline(pid: str, limit: Limit = 50):
        with connect(path) as db:
            profile(db, pid)
            items = []
            for table, category, clock in [("sources", "source", "occurred_at"), ("actions", "action", "occurred_at"),
                                           ("memory", "memory", "observed_at")]:
                batch = rows(db, f"SELECT * FROM {table} WHERE profile_id=? ORDER BY {clock} DESC,rowid DESC LIMIT ?", (pid, limit))
                items.extend({**r, "entry_type": category, "at": r[clock]} for r in batch)
            return sorted(items, key=lambda r: r["at"], reverse=True)[:limit]

    @app.post("/v1/profiles/{pid}/agent/review")
    def review(pid: str, body: Review = Review()):
        result = app.state.service.review(pid, "manual", body.reason)
        if result["status"] == "failed":
            raise HTTPException(503, detail=result)
        return result

    @app.get("/v1/profiles/{pid}/agent/runs")
    def runs(pid: str, limit: Limit = 30):
        with connect(path) as db:
            profile(db, pid)
            return rows(db, "SELECT * FROM runs WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))

    @app.get("/v1/profiles/{pid}/insights")
    def insights(pid: str, limit: Limit = 30):
        with connect(path) as db:
            profile(db, pid)
            items = rows(db, """SELECT i.*,t.state AS task_state,t.due_date,t.id AS task_id FROM insights i
                            JOIN tasks t ON t.profile_id=i.profile_id AND t.plan_item_id=i.plan_item_id
                            WHERE i.profile_id=? ORDER BY i.rowid DESC LIMIT ?""", (pid, limit))

            return [{**i, "evidence_current": evidence_current(db, pid, i["evidence"])} for i in items]

    @app.get("/v1/profiles/{pid}/tasks")
    def tasks(pid: str, limit: Limit = 30):
        with connect(path) as db:
            profile(db, pid)
            return [task_detail(db, pid, r["id"]) for r in rows(db,
                    "SELECT id FROM tasks WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))]

    @app.post("/v1/profiles/{pid}/tasks/{tid}/approve")
    def approve(pid: str, tid: str, body: Approval):
        return app.state.service.transition(pid, tid, "APPROVED", body.client_action_id, body.expected_revision)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/dismiss")
    def dismiss(pid: str, tid: str, body: Action):
        return app.state.service.transition(pid, tid, "DISMISSED", body.client_action_id)

    @app.get("/v1/demo/state")
    def demo_state():
        require_demo()
        with connect(path) as db:
            return {**one(db, "SELECT clock, variant,mode FROM settings"), **health()}

    @app.post("/v1/demo/reset")
    def reset(body: Reset = Reset()):
        require_demo()
        return app.state.service.reset(body.variant)

    @app.post("/v1/demo/advance")
    def advance(body: Advance = Advance()):
        require_demo()
        return app.state.service.advance()

    @app.post("/v1/demo/environment/{pid}")
    def environment(pid: str):
        require_demo()
        service = app.state.service
        with service.lock(pid):
            with connect(path) as db:
                current = now(db)
            return service.ingest(pollen(pid, current))

    @app.post("/v1/demo/confirm")
    def confirm(body: Confirmation):
        require_demo()
        return app.state.service.confirm(body)

    @app.get("/", include_in_schema=False)
    def console():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
