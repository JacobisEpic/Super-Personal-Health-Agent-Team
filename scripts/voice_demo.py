"""Standalone, development-only browser page for the live voice appointment demo. Isolated from STAR's main app.

    uv run --locked --env-file .env python -m uvicorn scripts.voice_demo:app --host 127.0.0.1 --port 8001
"""
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from app.voice import (CallLedger, CallStarted, VoiceClient, VoiceConfig, VoiceDuplicate, VoiceError, demo_request,
                       evaluate, place_call)

PAGE = Path(__file__).with_name("voice_demo.html")


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acknowledged_real_call: bool


def create_app(config=None, client=None, ledger_path=Path(".runtime") / "voice_calls.json", poll_timeout=600):
    config = config or VoiceConfig.from_env()
    client = client or VoiceClient(config)
    ledger = CallLedger(ledger_path)
    request = demo_request()
    key = f"browser:{request.patient_name}:{request.current_date}"
    state = {"phase": "idle", "conversation_id": None, "outcome": None, "error": None}
    lock = threading.Lock()
    app = FastAPI(title="STAR voice appointment demo (development only)", docs_url=None, redoc_url=None)

    def follow(started):
        try:
            conversation = client.wait_for_result(started.conversation_id, timeout=poll_timeout,
                                                  on_status=lambda s: state.update(phase=s))
            outcome = evaluate(conversation, request, started, config.agent_id)
            ledger.update(key, state=outcome.status)
            state.update(phase="complete", outcome=outcome.model_dump(mode="json"))
        except VoiceError as exc:
            state.update(phase="error", error=f"{exc.code}: {exc}")

    def run(started):
        threading.Thread(target=follow, args=(started,), daemon=True).start()

    entry = ledger.get(key)
    if entry and entry.get("state") == "pending" and entry.get("conversation_id"):
        state.update(phase="resuming", conversation_id=entry["conversation_id"])
        run(CallStarted(conversation_id=entry["conversation_id"], call_sid=entry.get("call_sid")))

    @app.get("/")
    def page():
        return FileResponse(PAGE)

    @app.get("/api/state")
    def status():
        missing = config.missing()
        return {"request": {**request.dynamic_variables(), "earliest_date": str(request.earliest_date),
                            "latest_date": str(request.latest_date),
                            "hours": f"{request.earliest_time:%H:%M}-{request.latest_time:%H:%M}"},
                "destination": config.masked_number if config.to_number else None, "enabled": config.enabled,
                "missing": missing, "ledger": ledger.get(key), **state}

    @app.post("/api/call", status_code=202)
    def start(body: Start):
        if not body.acknowledged_real_call:
            raise HTTPException(422, "Acknowledge that this places a real phone call")
        with lock:
            if state["phase"] not in ("idle",):
                raise HTTPException(409, "A call has already been started from this page")
            try:
                started = place_call(client, ledger, key, request)
            except VoiceDuplicate as exc:
                raise HTTPException(409, str(exc))
            except VoiceError as exc:
                state.update(error=f"{exc.code}: {exc}")  # place_call freed the key; nothing was dialed
                raise HTTPException(503 if exc.code in ("disabled", "missing_configuration") else 502, f"{exc.code}: {exc}")
            state.update(phase="initiated", conversation_id=started.conversation_id, error=None)
        run(started)
        return {"conversation_id": started.conversation_id}

    return app


app = create_app()
