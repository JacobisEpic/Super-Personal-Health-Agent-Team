"""Voice as an optional transport for one explicitly approved appointment request.

The approval dials once (the task ID is the duplicate-call key), the worker polls the conversation, and a validated
confirmation goes through the same `provider_confirmation` path as the simulated desk. A call never resolves a task
on its own unless it confirmed exactly the approved time; a different time waits for renewed approval.
"""
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .coordination import PROVIDERS, label
from .fixtures import fixture
from .store import calendar_offset, connect, encode, now, one, profile, rows, scoped, uid, utcnow
from .voice import (CONSTRAINT_REASONS, AppointmentRequest, CallLedger, CallStarted, VoiceAmbiguous, VoiceClient, VoiceConfig,
                    VoiceDuplicate, VoiceError, analysis_ready, evaluate, mask, place_call)
from .store import insert_event
from .workflow import VOICE_SOURCE, apply_confirmation, status_message, task_detail

log = logging.getLogger(__name__)
FOLLOW_UP = "Nothing was saved. Someone needs to follow up with the office."


class VoiceTransport:
    def __init__(self, config=None, ledger_path=None, transport=None, poll_timeout=900):
        self.config = config or VoiceConfig.from_env()
        self.client = VoiceClient(self.config, transport) if transport else VoiceClient(self.config)
        self.ledger = CallLedger(ledger_path or Path(".runtime") / "voice_calls.json")
        self.poll_timeout = poll_timeout

    @property
    def available(self):
        try:
            self.config.check(live=True)
        except VoiceError:
            return False
        return True

    def call_request(self, db, pid, request):
        return call_request(db, pid, request)

    def dial(self, db, pid, tid, actor, request):
        """Place the one call for this task. A failure proven to place no call fails the approval; an ambiguous one
        keeps the approval and is never redialed."""
        call_request = self.call_request(db, pid, request)
        state, conversation_id, call_sid, reasons = "pending", None, None, []
        try:
            started = place_call(self.client, self.ledger, tid, call_request)
            conversation_id, call_sid = started.conversation_id, started.call_sid
        except VoiceDuplicate:
            # An earlier approval dialed and then failed to commit. Adopt that call instead of dialing again.
            entry = self.ledger.get(tid) or {}
            conversation_id, call_sid = entry.get("conversation_id"), entry.get("call_sid")
            if not conversation_id:
                state, reasons = "follow_up", ["ambiguous_initiation"]
        except VoiceAmbiguous:
            state, reasons = "follow_up", ["ambiguous_initiation"]
        except VoiceError as exc:
            raise HTTPException(502, f"The phone call could not be started ({exc.code}: {str(exc)[:200]}). Nothing was "
                                     "submitted. Try again, or approve the simulated request instead.") from exc
        when = utcnow()
        db.execute("INSERT INTO voice_calls VALUES (?,?,?,?,?,?,?,NULL,?,NULL,?,?,'initiated')",
                   (tid, pid, state, conversation_id, call_sid, call_request.model_dump_json(), request["starts_at"],
                    encode(reasons), when, when))
        message = (f"I'm calling the office now at {mask(self.config.to_number)} to request {request['shared']['appointment']}. "
                   "I'll update this conversation when the call ends.") if state == "pending" else \
            ("I tried to call the office, but could not confirm that the call started. I will not call again automatically. "
             + FOLLOW_UP)
        return {"state": state, "conversation_id": conversation_id, "message": message}

    def poll(self, service):
        """One non-blocking lookup per pending call. Safe to repeat and across restarts."""
        with connect(service.path) as db:
            pending = rows(db, "SELECT * FROM voice_calls WHERE state='pending'")
        for call in pending:
            outcome, reasons = None, None
            try:
                conversation = self.client.get_conversation(call["conversation_id"])
                phase = str(conversation.get("status"))[:40]
                if phase != call["phase"]:
                    with connect(service.path) as db:
                        db.execute("UPDATE voice_calls SET phase=? WHERE task_id=? AND state='pending'", (phase, call["task_id"]))
                if conversation.get("status") == "failed" or (conversation.get("status") == "done" and analysis_ready(conversation)):
                    outcome = evaluate(conversation, AppointmentRequest.model_validate(call["call_request"]),
                                       CallStarted(conversation_id=call["conversation_id"], call_sid=call["call_sid"]),
                                       self.config.agent_id)
            except VoiceError as exc:
                log.warning("Voice lookup failed for task %s (%s)", call["task_id"], exc.code)
            if outcome is None:
                waited = datetime.fromisoformat(utcnow()) - datetime.fromisoformat(call["started_at"])
                if waited.total_seconds() < self.poll_timeout:
                    continue
                reasons = ["poll_timeout"]
            with service.household(), connect(service.path) as db:
                settle(db, call["profile_id"], call["task_id"], outcome, reasons)


def evidence(db, pid, tid):
    """What the call actually returned, for progressive disclosure: transcript, collected data, validation, timings."""
    call = one(db, "SELECT * FROM voice_calls WHERE profile_id=? AND task_id=?", (pid, tid))
    if not call:
        raise HTTPException(404, "No phone call was placed for this request")
    outcome = call["outcome"] or {}
    timings = {"approved_and_dialed_at": call["started_at"], "result_recorded_at": call["updated_at"] if call["state"] != "pending" else None,
               "call_duration_secs": outcome.get("call_duration_secs"), "total_secs": None, "post_call_processing_secs": None}
    if call["state"] != "pending":
        done = datetime.fromisoformat(call["updated_at"])
        timings["total_secs"] = round((done - datetime.fromisoformat(call["started_at"])).total_seconds(), 1)
        if outcome.get("call_started_unix") and outcome.get("call_duration_secs") is not None:
            timings["post_call_processing_secs"] = round(done.timestamp() - outcome["call_started_unix"] - outcome["call_duration_secs"], 1)
    return {**{k: call[k] for k in ("state", "phase", "conversation_id", "call_sid", "approved_at", "proposed_at", "reasons")},
            "request": call["call_request"], "outcome": outcome, "timings": timings}


def call_request(db, pid, request):
    """What the call may say and what it may book. Only the approved, consented `shared` request is used: the reason,
    the remembered preferences, and either the one approved time or the approved constraints with the busy times."""
    shared, zone = request["shared"], ZoneInfo(profile(db, pid)["timezone"])
    today = datetime.fromisoformat(now(db)).astimezone(zone).date()
    if calendar_offset(db):
        # The fictional timeline is on the real calendar, so the receptionist hears today's real date.
        today = min(today, datetime.now(zone).date())
    common = dict(patient_name=shared["patient"][:80], provider_name=PROVIDERS[request["provider_id"]]["name"],
                  appointment_reason=shared["reason"][:200], caregiver_name=shared["requested_by"][:80], timezone=zone.key,
                  current_date=today, remembered_preferences="; ".join(shared.get("preferences") or [])[:400] or "None on file")
    limits = shared.get("constraints")
    if limits and not request["starts_at"]:
        busy = limits["busy"]
        first, last = date.fromisoformat(limits["earliest_date"]), date.fromisoformat(limits["latest_date"])
        ruled_out = {datetime.fromisoformat(b["starts_at"]).astimezone(zone).date() for b in busy}
        # The call opens by asking for one concrete day; the full limits travel in `scheduling_constraints`.
        opening = next((d for d in (first + timedelta(days=i) for i in range((last - first).days + 1))
                        if d not in ruled_out and not (limits["weekdays_only"] and d.weekday() >= 5)), None)
        first_time = time.fromisoformat(limits["earliest_time"])
        suggest = (f" If you need to propose a time, propose {opening:%A}, {opening:%B} {opening.day} at "
                   f"{max(first_time, time(9)):%I:%M %p}.".replace(" 0", " ")) if opening else ""
        return AppointmentRequest(
            **common, preferred_window="a morning appointment in the coming week",
            earliest_date=date.fromisoformat(limits["earliest_date"]), latest_date=date.fromisoformat(limits["latest_date"]),
            weekdays_only=limits["weekdays_only"], earliest_time=time.fromisoformat(limits["earliest_time"]),
            latest_time=time.fromisoformat(limits["latest_time"]),
            busy=tuple((datetime.fromisoformat(b["starts_at"]), datetime.fromisoformat(b["ends_at"])) for b in busy),
            calendar_conflicts="; ".join(b["label"] for b in busy)[:600] or "None on file",
            scheduling_constraints=(f"Only {limits['label']}. Any other time needs the family's approval before it is booked."
                                    + suggest)[:400])
    at = datetime.fromisoformat(request["starts_at"]).astimezone(zone)
    exact = f"{at:%A}, {at:%B} {at.day}, {at.year} at {at:%I:%M %p}".replace(" 0", " ")
    return AppointmentRequest(
        **common, preferred_window=exact, follow_up_deadline=date.fromisoformat(scoped(db, "tasks", pid, request["task_id"])["due_date"]),
        earliest_date=today, latest_date=today + timedelta(days=365), weekdays_only=False,
        earliest_time=time(0), latest_time=time(23, 59),
        scheduling_constraints=f"Only {exact}. Any other time needs the family's approval before it is booked.")


def set_state(db, tid, state, reasons=(), proposed_at=None, outcome=None):
    db.execute("""UPDATE voice_calls SET state=?,reasons=?,proposed_at=?,outcome=COALESCE(?,outcome),updated_at=?
                  WHERE task_id=?""", (state, encode(list(reasons)), proposed_at, outcome and encode(outcome), utcnow(), tid))


def follow_up(db, pid, tid, reasons, outcome=None, text="The call did not confirm an appointment"):
    set_state(db, tid, "follow_up", reasons, outcome=outcome)
    detail = f" ({', '.join(r.replace('_', ' ') for r in reasons)})" if reasons else ""
    status_message(db, pid, tid, "VOICE_FOLLOW_UP", f"{text}{detail}. {FOLLOW_UP}")


def settle(db, pid, tid, outcome, reasons=None):
    """Apply a finished call to its task: confirm the approved time, ask again for a different one, else hand off."""
    call = one(db, "SELECT * FROM voice_calls WHERE profile_id=? AND task_id=?", (pid, tid))
    task = task_detail(db, pid, tid)
    if not call or call["state"] != "pending":
        return
    if task["state"] != "REQUESTED":
        return set_state(db, tid, "superseded", ["task_no_longer_requested"])
    if outcome is None:
        return follow_up(db, pid, tid, reasons, text="I could not retrieve the result of the call")
    summary = outcome.model_dump(mode="json")
    proposed, constraints = outcome.offered_at, not call["approved_at"]
    # Approved constraints: an explicitly confirmed time that only breaks them is not saved; it waits for renewed approval.
    outside = constraints and proposed and outcome.reasons and set(outcome.reasons) <= CONSTRAINT_REASONS
    if outcome.status != "confirmed" and not outside:
        return follow_up(db, pid, tid, outcome.reasons or [outcome.status], summary)
    if not constraints and proposed == datetime.fromisoformat(call["approved_at"]):
        return confirm(db, pid, task, call, call["approved_at"], summary)
    if proposed <= datetime.fromisoformat(now(db)) + timedelta(minutes=1):
        return follow_up(db, pid, tid, ["offered_time_is_before_the_review_clock"], summary,
                         f"The office offered {label(proposed.isoformat())}, which cannot be recorded")
    if constraints and not outside:
        return confirm(db, pid, task, call, proposed.isoformat(), summary)
    reasons = outcome.reasons if outside else ["time_differs_from_approved_request"]
    set_state(db, tid, "needs_approval", reasons, proposed.isoformat(), summary)
    status_message(db, pid, tid, "VOICE_CHANGED", (
        f"The office confirmed {label(proposed.isoformat())}, which is outside what you approved "
        f"({', '.join(r.replace('_', ' ') for r in reasons)})." if constraints else
        f"The office offered {label(proposed.isoformat())} instead of the approved {label(call['approved_at'])}.")
        + " I have not saved it. Approve the new time or decline it.")


def confirm(db, pid, task, call, appointment_at, summary):
    """Record the confirmation through the existing provider_confirmation path, or hand off if it is rejected."""
    request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, task["id"]))
    when = now(db)
    if one(db, "SELECT mode FROM settings")["mode"] == "demo":
        when = (datetime.fromisoformat(when) + timedelta(minutes=1)).isoformat()
    reference = summary.get("confirmation_reference")
    text = (f'Phone confirmation: {request["shared"]["provider"]} confirmed {request["shared"]["patient"]} for '
            f'{label(appointment_at)}.' + (f" Confirmation reference {reference}." if reference else ""))
    db.execute("SAVEPOINT voice_confirm")
    try:
        if when > now(db):
            db.execute("UPDATE settings SET clock=?", (when,))
        if not request["starts_at"]:  # Constraints were approved: the booked time is now the request's time.
            db.execute("UPDATE requests SET starts_at=?,shared=?,updated_at=? WHERE task_id=?", (
                appointment_at, encode({**request["shared"], "appointment": label(appointment_at)}), now(db), task["id"]))
        event = fixture(pid, f'voice-{call["conversation_id"]}', "mock_provider", VOICE_SOURCE, "provider_confirmation",
                        when, text, task_id=task["id"], plan_item_id=task["plan_item_id"], appointment_at=appointment_at)
        source, _ = insert_event(db, event)
        apply_confirmation(db, source)
    except (HTTPException, ValueError) as exc:
        db.execute("ROLLBACK TO voice_confirm")
        db.execute("RELEASE voice_confirm")
        detail = exc.detail if isinstance(exc, HTTPException) else "invalid confirmation"
        follow_up(db, pid, task["id"], ["confirmation_rejected"], summary, f"The call's confirmation could not be recorded: {detail}")
        return False
    db.execute("RELEASE voice_confirm")
    set_state(db, task["id"], "confirmed", outcome=summary)
    return True


def decide(db, pid, tid, actor, client_id, proposed_at=None):
    """Renewed approval (proposed_at given) or decline of the different time a call returned."""
    event = "REAPPROVED" if proposed_at else "CHANGE_DECLINED"
    task = task_detail(db, pid, tid)
    if any(a["event_type"] == event and a["client_action_id"] == client_id for a in task["actions"]):
        return task
    call = one(db, "SELECT * FROM voice_calls WHERE profile_id=? AND task_id=?", (pid, tid))
    if not call or call["state"] != "needs_approval" or task["state"] != "REQUESTED":
        raise HTTPException(409, "There is no changed appointment waiting for approval")
    if proposed_at and proposed_at != datetime.fromisoformat(call["proposed_at"]):
        raise HTTPException(409, "The proposed appointment changed. Review it again before approving.")
    db.execute("INSERT INTO actions VALUES (?,?,?,?,?,?,?,?)", (uid("action"), pid, tid, event, actor, now(db), client_id,
               encode({"approved_at": call["approved_at"], "proposed_at": call["proposed_at"]})))
    if not proposed_at:
        set_state(db, tid, "follow_up", ["changed_time_declined"])
        status_message(db, pid, tid, "VOICE_DECLINED", f"You declined {label(call['proposed_at'])}. Nothing was saved. The office "
                       "may still be holding that time, so someone needs to follow up with them.")
        return task_detail(db, pid, tid)
    request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, tid))
    same_time = [s for s in rows(db, "SELECT * FROM slots WHERE provider_id=?", (request["provider_id"],))
                 if datetime.fromisoformat(s["starts_at"]) == proposed_at]
    if any(s["status"] != "open" and s["id"] != request["slot_id"] for s in same_time):
        follow_up(db, pid, tid, ["time_already_booked"], text=f"{label(call['proposed_at'])} is already booked in the calendar")
        return task_detail(db, pid, tid)
    match = same_time[0]["id"] if same_time else None
    db.execute("SAVEPOINT voice_reapprove")
    db.execute("UPDATE slots SET status='open' WHERE id=? AND status='held'", (request["slot_id"],))
    db.execute("UPDATE requests SET slot_id=?,starts_at=?,shared=?,updated_at=? WHERE task_id=?",
               (match, call["proposed_at"], encode({**request["shared"], "appointment": label(call["proposed_at"])}), now(db), tid))
    if not confirm(db, pid, task, call, call["proposed_at"], call["outcome"] or {}):
        # Keep the original request and hand off, rather than leaving a time that can never be approved.
        db.execute("ROLLBACK TO voice_reapprove")
        follow_up(db, pid, tid, ["confirmation_rejected"], text="The new time could not be recorded")
    db.execute("RELEASE voice_reapprove")
    return task_detail(db, pid, tid)
