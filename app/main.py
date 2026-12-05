import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event as StopEvent, Thread
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .access import MEMBERS, ACT, VIEW, acting_user, authorize, household_view, relationship
from .fixtures import pollen
from . import records as fhir
from .signals import combined_signals
from .coordination import coordinate, prepare_request, visit_summary
from .domain import Action, Advance, Approval, ChangedTime, Chat, Confirmation, Event, ProviderStatus, Reset, Review, SlotChoice
from .model import ChatGPTModel, LiveModel, MockModel
from .service import Service
from .voice_transport import VoiceTransport
from .store import PROFILES, connect, now, one, profile, rows, scoped
from .workflow import evidence_current, task_detail

STATIC = Path(__file__).parent / "static"
Limit = Annotated[int, Query(ge=1, le=100)]
Actor = Annotated[str | None, Depends(acting_user)]


def create_app(path=None, provider=None, demo=None, interval=None, auth=None, voice=None, calendar=None, prepared=()):
    # required: every patient route needs X-Acting-User (fail closed). legacy: no header acts as the URL patient.
    auth = auth or os.getenv("HOUSEHOLD_AUTH") or "required"
    if auth not in {"required", "legacy"}:
        raise ValueError("HOUSEHOLD_AUTH must be required or legacy")
    demo = (os.getenv("DEMO_MODE") or "true").lower() == "true" if demo is None else demo
    mode = os.getenv("LLM_MODE") or "mock"
    if mode not in {"mock", "live", "chatgpt"}:
        raise ValueError("LLM_MODE must be mock, live or chatgpt")
    model = provider or {"live": LiveModel, "chatgpt": ChatGPTModel}.get(mode, MockModel)()
    path = path or Path(".runtime") / ("synthetic-demo.sqlite3" if demo else "synthetic-wall.sqlite3")
    interval = float(os.getenv("WORKER_INTERVAL") or "2") if interval is None else interval
    if not 0.05 <= interval <= 3600:
        raise ValueError("Worker interval must be between 0.05 and 3600 seconds")
    worker_error = None
    # real: the fictional timeline is moved by whole weeks onto today's calendar, so a live phone call discusses real
    # upcoming dates. Applied when the demo data is seeded or reset. Defaults to real only when live calls are enabled.
    calendar = calendar or os.getenv("DEMO_CALENDAR") or ("fixed" if voice else None)
    voice = voice or VoiceTransport(ledger_path=Path(path).parent / "voice_calls.json")
    calendar = calendar or ("real" if voice.available else "fixed")
    if calendar not in {"fixed", "real"}:
        raise ValueError("DEMO_CALENDAR must be fixed or real")

    @asynccontextmanager
    async def lifespan(app):
        nonlocal worker_error
        service = app.state.service = Service(path, model, demo, voice, calendar, prepared)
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
                           allow_headers=["Content-Type", "X-Acting-User"])

    def who(actor, pid=None, need=VIEW):
        """Resolve the acting user and enforce the household policy before any patient data is read."""
        if actor is None:
            if auth == "required" or pid is None:
                raise HTTPException(401, "Send X-Acting-User to identify the acting household member")
            actor = pid
        return authorize(actor, pid, need) if pid else actor

    def require_demo():
        if not demo:
            raise HTTPException(404, "Demo controls are disabled")

    @app.get("/health")
    def health():
        return {"status": "degraded" if worker_error or not model.configured else "ok", "llm_mode": model.mode,
                "configured": model.configured, "worker_running": app.state.worker.is_alive(), "worker_error": worker_error,
                "demo_mode": demo, "voice_enabled": voice.available}

    @app.get("/v1/identities")
    def identities():
        """Synthetic sign-in picker: names only. No health data or access grants are exposed without an acting user."""
        return [{"id": k, "display_name": m["display_name"]} for k, m in MEMBERS.items()]

    @app.get("/v1/profiles")
    def profiles(actor: Actor):
        if actor is None and auth == "required":
            who(actor)
        with connect(path) as db:
            people = [profile(db, pid) for pid in PROFILES]
        if actor is None:
            return people
        return [{**p, "relationship": relationship(actor, p["id"]),
                 "access": "allowed" if relationship(actor, p["id"]) else "restricted"} for p in people]

    @app.get("/v1/household")
    def household(actor: Actor):
        return household_view(who(actor))

    @app.get("/v1/household/admin")
    def household_admin(actor: Actor):
        actor = who(actor)
        visible = [pid for pid in MEMBERS if relationship(actor, pid)]
        with connect(path) as db:
            clock = now(db)
            devices = rows(db, f"""SELECT profile_id,source_name,json_extract(payload,'$.device_id') AS device_id,
                               json_group_array(DISTINCT json_extract(payload,'$.observation_type')) AS metrics,
                               MAX(occurred_at) AS last_reading FROM sources WHERE source_type='wearable' AND occurred_at<=?
                               AND profile_id IN ({",".join("?" * len(visible))}) GROUP BY profile_id,source_name""",
                           (clock, *visible))
        return {**household_view(actor), **fhir.admin(actor, [
            {"name": d["source_name"], "person": MEMBERS[d["profile_id"]]["display_name"], "status": "connected",
             "metrics": [m.replace("_", " ") for m in json.loads(d["metrics"])], "sync": "continuous",
             "last_reading": d["last_reading"]} for d in devices])}

    @app.post("/v1/events")
    def ingest(event: Event):
        return app.state.service.ingest(event)

    @app.post("/v1/profiles/{pid}/chat")
    def chat(pid: str, actor: Actor, body: Chat):
        return app.state.service.chat(pid, body, who(actor, pid))

    @app.get("/v1/profiles/{pid}/messages")
    def messages(pid: str, actor: Actor, limit: Limit = 40):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return rows(db, "SELECT * FROM messages WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))[::-1]

    @app.get("/v1/profiles/{pid}/sources")
    def sources(pid: str, actor: Actor, source_type: Literal["ehr", "patient", "environment", "mock_provider", "wearable", "care_team"] | None = None,
                limit: Limit = 40):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return rows(db, """SELECT * FROM sources WHERE profile_id=? AND (? IS NULL OR source_type=?)
                        ORDER BY occurred_at DESC,rowid DESC LIMIT ?""", (pid, source_type, source_type, limit))

    @app.get("/v1/profiles/{pid}/sources/{sid}")
    def source(pid: str, actor: Actor, sid: str):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return scoped(db, "sources", pid, sid)

    @app.get("/v1/profiles/{pid}/records")
    def records(pid: str, actor: Actor):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return fhir.summary(pid, now(db))

    @app.get("/v1/profiles/{pid}/records/{kind}/{rid}")
    def record(pid: str, actor: Actor, kind: str, rid: str):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return fhir.resource(pid, f"{kind}/{rid}", now(db))

    @app.get("/v1/profiles/{pid}/signals")
    def signals(pid: str, actor: Actor):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return combined_signals(db, pid)

    @app.get("/v1/profiles/{pid}/memory")
    def memory(pid: str, actor: Actor, kind: Literal["clinical", "episodic", "semantic"] | None = None,
               status: Literal["active", "superseded", "all"] = "active", limit: Limit = 40):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return rows(db, """SELECT * FROM memory WHERE profile_id=? AND (? IS NULL OR kind=?)
                            AND (?='all' OR status=?) ORDER BY observed_at DESC,rowid DESC LIMIT ?""",
                        (pid, kind, kind, status, status, limit))

    @app.get("/v1/profiles/{pid}/timeline")
    def timeline(pid: str, actor: Actor, limit: Limit = 50):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            items = []
            for table, category, clock in [("sources", "source", "occurred_at"), ("actions", "action", "occurred_at"),
                                           ("memory", "memory", "observed_at")]:
                batch = rows(db, f"SELECT * FROM {table} WHERE profile_id=? ORDER BY {clock} DESC,rowid DESC LIMIT ?", (pid, limit))
                items.extend({**r, "entry_type": category, "at": r[clock]} for r in batch)
            return sorted(items, key=lambda r: r["at"], reverse=True)[:limit]

    @app.post("/v1/profiles/{pid}/agent/review")
    def review(pid: str, actor: Actor, body: Review = Review()):
        who(actor, pid)
        result = app.state.service.review(pid, "manual", body.reason)
        if result["status"] == "failed":
            raise HTTPException(503, detail=result)
        return result

    @app.get("/v1/profiles/{pid}/agent/runs")
    def runs(pid: str, actor: Actor, limit: Limit = 30):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return rows(db, "SELECT * FROM runs WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))

    @app.get("/v1/profiles/{pid}/insights")
    def insights(pid: str, actor: Actor, limit: Limit = 30):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            items = rows(db, """SELECT i.*,t.state AS task_state,t.due_date,t.id AS task_id FROM insights i
                            JOIN tasks t ON t.profile_id=i.profile_id AND t.plan_item_id=i.plan_item_id
                            WHERE i.profile_id=? ORDER BY i.rowid DESC LIMIT ?""", (pid, limit))

            return [{**i, "evidence_current": evidence_current(db, pid, i["evidence"])} for i in items]

    @app.get("/v1/profiles/{pid}/tasks")
    def tasks(pid: str, actor: Actor, limit: Limit = 30):
        who(actor, pid)
        with connect(path) as db:
            profile(db, pid)
            return [task_detail(db, pid, r["id"]) for r in rows(db,
                    "SELECT id FROM tasks WHERE profile_id=? ORDER BY rowid DESC LIMIT ?", (pid, limit))]

    @app.post("/v1/profiles/{pid}/tasks/{tid}/approve")
    def approve(pid: str, actor: Actor, tid: str, body: Approval):
        actor = who(actor, pid, ACT)
        return app.state.service.transition(pid, tid, "APPROVED", body.client_action_id, body.expected_revision, actor,
                                            body.transport)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/voice/approve")
    def approve_changed_time(pid: str, actor: Actor, tid: str, body: ChangedTime):
        """Renewed approval when a call returned a different time than the approved request."""
        actor = who(actor, pid, ACT)
        return app.state.service.voice_decision(pid, tid, actor, body.client_action_id, body.proposed_at)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/voice/decline")
    def decline_changed_time(pid: str, actor: Actor, tid: str, body: Action):
        actor = who(actor, pid, ACT)
        return app.state.service.voice_decision(pid, tid, actor, body.client_action_id)

    @app.get("/v1/profiles/{pid}/tasks/{tid}/voice")
    def voice_call(pid: str, actor: Actor, tid: str):
        """The actual call behind a request: transcript, collected data, validation result and timings."""
        who(actor, pid)
        return app.state.service.voice_evidence(pid, tid)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/dismiss")
    def dismiss(pid: str, actor: Actor, tid: str, body: Action):
        actor = who(actor, pid, ACT)
        return app.state.service.transition(pid, tid, "DISMISSED", body.client_action_id, actor=actor)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/coordinate")
    def coordinate_task(pid: str, actor: Actor, tid: str):
        """Read-only tools: provider, insurance, simulated eligibility and network, preferences, appointment options."""
        actor = who(actor, pid)
        with app.state.service.lock(pid), connect(path) as db:
            return coordinate(db, pid, tid, actor)

    @app.post("/v1/profiles/{pid}/tasks/{tid}/request")
    def prepare(pid: str, actor: Actor, tid: str, body: SlotChoice):
        """Prepare the request for review: one exact time, or the scheduling constraints. Requires permission to act;
        approval is a separate step."""
        actor = who(actor, pid, ACT)
        with app.state.service.lock(pid), connect(path) as db:
            shared = prepare_request(db, pid, tid, actor, body.slot_id)
            return {"shared": shared, "task": task_detail(db, pid, tid)}

    @app.get("/v1/profiles/{pid}/tasks/{tid}/request")
    def request_state(pid: str, actor: Actor, tid: str):
        who(actor, pid)
        with connect(path) as db:
            scoped(db, "tasks", pid, tid)
            return {"request": one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, tid)),
                    "tool_calls": rows(db, "SELECT * FROM tool_calls WHERE profile_id=? AND task_id=? ORDER BY rowid", (pid, tid))}

    @app.get("/v1/profiles/{pid}/tasks/{tid}/visit-summary")
    def summary(pid: str, actor: Actor, tid: str):
        who(actor, pid)
        with connect(path) as db:
            return visit_summary(db, pid, tid)

    @app.post("/v1/demo/slots/{slot_id}/unavailable")
    def take_slot(slot_id: str, actor: Actor):
        """Presenter control: simulate another patient booking this time."""
        require_demo()
        if auth == "required":
            who(actor)
        with app.state.service.household(), connect(path) as db:
            if not one(db, "SELECT id FROM slots WHERE id=? AND status='open'", (slot_id,)):
                raise HTTPException(409, "Slot is not open")
            db.execute("UPDATE slots SET status='unavailable' WHERE id=?", (slot_id,))
            return {"slot_id": slot_id, "status": "unavailable"}

    @app.post("/v1/demo/providers/{provider_id}/status")
    def provider_status(provider_id: str, body: ProviderStatus, actor: Actor):
        """Presenter control: simulate a scheduling system outage and recovery."""
        require_demo()
        if auth == "required":
            who(actor)
        with connect(path) as db:
            if not one(db, "SELECT id FROM providers WHERE id=?", (provider_id,)):
                raise HTTPException(404, "Unknown provider")
            db.execute("UPDATE providers SET status=? WHERE id=?", (body.status, provider_id))
            return {"provider_id": provider_id, "status": body.status}

    @app.get("/v1/demo/state")
    def demo_state():
        require_demo()
        with connect(path) as db:
            return {**one(db, "SELECT clock, variant,mode FROM settings"), **health()}

    @app.post("/v1/demo/reset")
    def reset(actor: Actor, body: Reset = Reset()):
        require_demo()
        if auth == "required":
            who(actor)
        return app.state.service.reset(body.variant)

    @app.post("/v1/demo/advance")
    def advance(actor: Actor, body: Advance = Advance()):
        require_demo()
        if actor is None and auth == "required":
            who(actor)
        result = app.state.service.advance()
        if actor is None:
            return result
        with connect(path) as db:
            owners = {r["id"]: r["profile_id"] for r in rows(db, "SELECT id,profile_id FROM sources WHERE id IN (%s)"
                      % ",".join("?" * len(result["injected_event_ids"])), tuple(result["injected_event_ids"]))}
        return {**result, "runs": [r for r in result["runs"] if relationship(actor, r["profile_id"])],
                "injected_event_ids": [i for i in result["injected_event_ids"] if relationship(actor, owners[i])]}

    @app.post("/v1/demo/sync")
    def sync(actor: Actor):
        """Presenter control: the same upstream pull the worker runs, followed by an event-driven review."""
        require_demo()
        if actor is None and auth == "required":
            who(actor)
        result = app.state.service.sync(review=True)
        if actor is None:
            return result
        return {**result, "created": [e for e in result["created"] if relationship(actor, e["profile_id"])],
                "runs": [r for r in result["runs"] if relationship(actor, r["profile_id"])]}

    @app.post("/v1/demo/environment/{pid}")
    def environment(pid: str, actor: Actor):
        require_demo()
        who(actor, pid)
        service = app.state.service
        with service.lock(pid):
            with connect(path) as db:
                current = now(db)
            return service.ingest(pollen(pid, current))

    @app.post("/v1/demo/confirm")
    def confirm(body: Confirmation, actor: Actor):
        require_demo()
        who(actor, body.profile_id, ACT)
        return app.state.service.confirm(body)

    @app.get("/", include_in_schema=False)
    def console():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
