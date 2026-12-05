"""Deterministic evidence and lifecycle policy for the one supported coordination action."""
from datetime import datetime
from hashlib import sha256

from fastapi import HTTPException

from .context import citation, matches_trigger
from .access import MEMBERS
from .coordination import PCP, ZONE, label, submit_request
from .store import add_memory, encode, now, one, rows, scoped, uid

VOICE_SOURCE = "Phone call to scheduling desk"
CAREGIVER_SOURCE = "Caregiver conversation"


class EvidenceError(ValueError):
    pass


def validate_candidate(candidate, context, verify=None):
    plan = next((p for p in context["plans"] if p["id"] == candidate.plan_item_id), None)
    if not plan or plan["resolution_event_id"] or plan["action_type"] != candidate.action_type:
        raise EvidenceError("missing_or_inactive_plan")
    source_ids = [ref.id for ref in candidate.evidence]
    sources = context["sources"]
    references = {(r.id, r.memory_id) for r in candidate.evidence}
    if len(references) != len(source_ids) or any(sid not in sources for sid in source_ids):
        raise EvidenceError("evidence_outside_retrieval_or_repeated")
    instructions = [r.id for r in candidate.evidence if r.role == "clinician_instruction"]
    needs_report = bool(plan["trigger_conditions"])
    if instructions != [plan["source_id"]] or needs_report != any(r.role == "patient_report" for r in candidate.evidence):
        raise EvidenceError("missing_instruction_or_patient_report")
    evidence = []
    for ref in candidate.evidence:
        fact = None
        if ref.role == "patient_report" or (ref.role == "possible_context" and sources[ref.id]["type"] != "environment"):
            # A report is the patient's own symptom, or an observation an authorized caregiver made in conversation.
            caregiver = sources[ref.id]["name"].startswith(CAREGIVER_SOURCE)
            categories = ({"symptom", "observation"} if caregiver else {"symptom"}) if ref.role == "patient_report" else \
                {"clinical_fact", "clinical_encounter", "routine"}
            matches = [f for f in context["facts"] if f["source_id"] == ref.id and f["category"] in categories
                       and (not ref.memory_id or ref.memory_id == f["id"])]
            if len(matches) != 1 or (ref.role == "patient_report" and sources[ref.id]["type"] != "patient"):
                raise EvidenceError("unsupported_or_ambiguous_memory_evidence")
            fact = matches[0]
            if ref.role == "patient_report" and not verify and not matches_trigger(plan["trigger_conditions"], fact["source_excerpt"]):
                raise EvidenceError("report_does_not_support_plan_trigger")
        elif ref.role == "clinician_instruction" and ref.memory_id:
            if not any(f["id"] == ref.memory_id and f["source_id"] == ref.id and f["category"] == "care_plan"
                       for f in context["facts"]):
                raise EvidenceError("unsupported_instruction_reference")
        elif ref.memory_id:
            raise EvidenceError("unexpected_memory_reference")
        evidence.append(citation(context, ref.id, ref.role, fact))
    if verify and not verify(plan, evidence, candidate.recommendation):
        raise EvidenceError("recommendation_not_supported_by_cited_records")
    return plan, evidence


def propose(db, pid, run_id, candidate, plan, evidence):
    task = one(db, "SELECT * FROM tasks WHERE profile_id=? AND plan_item_id=?", (pid, plan["id"]))
    if task:
        previous = {(e["id"], e.get("memory_id"), e["role"]) for e in task["evidence"]}
        selected = {(e["id"], e.get("memory_id"), e["role"]) for e in evidence}
        if task["state"] != "PROPOSED" or (selected <= previous and evidence_current(db, pid, task["evidence"])):
            return None
    when = now(db)
    report = next((e for e in evidence if e["role"] == "patient_report"), None)
    instruction = next(e for e in evidence if e["role"] == "clinician_instruction")
    reports = [e for e in evidence if e["role"] == "patient_report"]
    if reports and all(e["source_name"].startswith(CAREGIVER_SOURCE) for e in reports):
        # Addressed to the caregiver. It quotes what they said and what the clinician wrote, and concludes nothing more.
        first = MEMBERS[pid]["display_name"].split()[0]
        def day(value):
            t = datetime.fromisoformat(value).astimezone(ZONE)
            return f"{t:%B} {t.day}"
        said = "; ".join(f'“{e["excerpt"]}” ({day(e["occurred_at"])})' for e in sorted(reports, key=lambda e: e["occurred_at"]))
        summary = (f'You have told me these things about {first}: {said}. '
                   f'At {first}\'s visit on {day(instruction["occurred_at"])}, {instruction["source_name"]} recorded this plan: “{plan["instruction"]}” '
                   f'No follow-up is confirmed in the available records, and the plan is due by {plan["due_date"]}. '
                   f'I can\'t say what these changes mean; that is for the clinician to assess.')
        draft = (f'{first}\'s care plan asks for a follow-up visit if caregiver-reported difficulties increase. '
                 f'Her caregiver has reported: {said}. Could you help schedule the visit by {plan["due_date"]}?')
    elif report:
        summary = f'You reported “{report["excerpt"]}” Your care plan says “{plan["instruction"]}” Follow-up is unconfirmed in the available records.'
        draft = (f'The care plan requests follow-up by {plan["due_date"]}. '
                 f'{report["source_name"]} reported “{report["excerpt"]}” Could you help schedule the visit?')
    else:
        summary = (f'{instruction["source_name"]} documented “{plan["instruction"]}” It is due by {plan["due_date"]}, '
                   'and no appointment is confirmed in the available records.')
        draft = f'Please schedule a follow-up visit by {plan["due_date"]}. Reason: {plan["instruction"]}'
    uncertainty = "An appointment may have been arranged elsewhere."
    if any(e["role"] == "possible_context" for e in evidence):
        uncertainty += " The additional records provide context. They do not establish what caused the reported symptoms."
    title = "Arrange follow-up"
    offer = ("Would you like me to help arrange the visit and prepare a summary of your observations for it?"
             if reports and reports[0]["source_name"].startswith(CAREGIVER_SOURCE) else "Would you like me to help arrange it?")
    message = candidate.recommendation or f"{summary} {offer}"
    summary = candidate.recommendation or summary
    if task:
        db.execute("UPDATE tasks SET evidence=?,draft=?,updated_at=? WHERE profile_id=? AND id=?",
                   (encode(evidence), draft, when, pid, task["id"]))
        # The draft no longer describes the prepared appointment, so the user must choose and review again.
        db.execute("DELETE FROM requests WHERE profile_id=? AND task_id=? AND status IN ('prepared','stale')", (pid, task["id"]))
        db.execute("""UPDATE insights SET summary=?,uncertainty=?,evidence=?,originating_run_id=?
                      WHERE profile_id=? AND plan_item_id=?""", (summary, uncertainty, encode(evidence), run_id, pid, plan["id"]))
        insight = one(db, "SELECT id FROM insights WHERE profile_id=? AND plan_item_id=?", (pid,plan["id"]))
        iid, tid = insight["id"], task["id"]
    else:
        iid, tid = uid("ins"), uid("task")
        db.execute("INSERT INTO insights VALUES (?,?,?,?,?,?,?,?,?,?)", (iid, pid, plan["id"], "Follow-up needs confirmation",
                   summary, uncertainty, title, encode(evidence), when, run_id))
        db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", (tid, pid, plan["id"], candidate.action_type,
                   title, plan["due_date"], "PROPOSED", encode(evidence), draft, run_id, when, when))
    db.execute("""INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(profile_id,client_id,role)
                  DO UPDATE SET content=excluded.content,result=excluded.result""", (uid("proactive"), pid, "assistant",
               message, when, plan["source_id"], f"proactive-{iid}", "proactive",
               encode({"kind": "proactive", "insight_id": iid, "task_id": tid, "evidence_ids": list(dict.fromkeys(e["id"] for e in evidence))})))
    return iid, tid


def audit(db, pid, tid, state, actor, client_id, payload=None):
    aid = uid("action")
    when = now(db)
    db.execute("INSERT INTO actions VALUES (?,?,?,?,?,?,?,?)", (aid, pid, tid, state, actor, when, client_id, encode(payload or {})))
    db.execute("UPDATE tasks SET state=?,updated_at=? WHERE profile_id=? AND id=?", (state, when, pid, tid))
    return aid


def evidence_current(db, pid, evidence):
    for ref in evidence:
        if ref["role"] == "patient_report":
            if not one(db, """SELECT id FROM memory WHERE profile_id=? AND source_id=? AND status='active'
                       AND category IN ('symptom','observation') AND (? IS NULL OR id=?)""",
                       (pid, ref["id"], ref.get("memory_id"), ref.get("memory_id"))):
                return False
    return True


def task_detail(db, pid, tid):
    task = scoped(db, "tasks", pid, tid)
    task["revision"] = sha256(encode([task["draft"], task["evidence"]]).encode()).hexdigest()
    task["evidence_current"] = evidence_current(db, pid, task["evidence"])
    task["actions"] = rows(db, "SELECT * FROM actions WHERE profile_id=? AND task_id=? ORDER BY rowid", (pid, tid))
    request = one(db, "SELECT status,shared FROM requests WHERE profile_id=? AND task_id=?", (pid, tid))
    task["request_status"] = request["status"] if request else None
    # What the caregiver is asked to authorize, or has authorized, STAR to use and share for this request.
    task["authorized"] = request["shared"] if request else None
    task["coordinated"] = bool(one(db, "SELECT id FROM tool_calls WHERE profile_id=? AND task_id=? LIMIT 1", (pid, tid)))
    task["requires_slot"] = task["action_type"] == "arrange_followup" and pid in PCP
    call = one(db, "SELECT * FROM voice_calls WHERE profile_id=? AND task_id=?", (pid, tid))
    task["voice"] = call and {**{k: call[k] for k in ("state", "phase", "conversation_id", "approved_at", "proposed_at", "reasons")},
                              "proposed_label": call["proposed_at"] and label(call["proposed_at"])}
    task["stage"] = stage(task)
    return task


def stage(task):
    """The one user-facing appointment state, derived from stored task, request and call state."""
    voice = task["voice"] or {}
    if task["state"] == "RESOLVED":
        return "confirmed"
    if task["state"] == "REQUESTED":
        if voice.get("state") == "pending":
            return "calling" if voice.get("phase") in (None, "initiated", "in-progress") else "waiting"
        return {"needs_approval": "ready_for_approval", "follow_up": "unable_to_confirm"}.get(voice.get("state"), "waiting")
    if task["state"] == "PROPOSED" and task["request_status"] == "prepared":
        return "ready_for_approval"
    return None


def status_message(db, pid, tid, state, text, source_id=None):
    db.execute("INSERT OR IGNORE INTO messages VALUES (?,?,?,?,?,?,?,?,?)", (uid("status"), pid, "assistant", text, now(db),
               source_id, f"status-{tid}-{state}", "status", encode({"kind": "status", "task_id": tid, "state": state})))


def act(db, pid, tid, action, client_id, expected_revision=None, actor="patient", voice=None, transport="simulated"):
    task = task_detail(db, pid, tid)
    if any(a["event_type"] == action and a["client_action_id"] == client_id for a in task["actions"]):
        return task
    if task["state"] != "PROPOSED":
        raise HTTPException(409, "This action requires a proposed task")
    if expected_revision and expected_revision != task["revision"]:
        raise HTTPException(409, "The proposed request changed. Inspect the updated draft before approving.")
    if action == "APPROVED" and not task["evidence_current"]:
        raise HTTPException(409, "Patient evidence changed. Review the updated report before approving.")
    # Where a simulated scheduling directory covers the patient, consent is given for a specific chosen appointment.
    if action == "APPROVED" and task["action_type"] == "arrange_followup" and PCP.get(pid) and \
            not one(db, "SELECT task_id FROM requests WHERE task_id=?", (tid,)):
        raise HTTPException(409, "Choose an appointment option to prepare the request before approval.")
    dial = None
    if action == "APPROVED" and transport == "voice":
        if not voice or not voice.available:
            raise HTTPException(409, "Phone calls are not enabled on this server. Approve the simulated request instead.")
        if not one(db, "SELECT task_id FROM requests WHERE task_id=?", (tid,)):
            raise HTTPException(409, "A phone call needs a chosen appointment. Approve the simulated request instead.")
        dial = lambda request: voice.dial(db, pid, tid, actor, request)
    request = submit_request(db, pid, tid, actor, dial) if action == "APPROVED" else None
    audit(db, pid, tid, action, actor, client_id, {"transport": transport} if dial else None)
    if action == "APPROVED":
        call = request and request["call"]
        rid = audit(db, pid, tid, "REQUESTED", "voice call" if call else "simulated scheduling desk", client_id,
                    {"draft": task["draft"], **({"shared": request["shared"]} if request else {}),
                     **({"transport": "voice", "conversation_id": call["conversation_id"]} if call else {})})
        db.execute("UPDATE tasks SET request_id=? WHERE profile_id=? AND id=?", (rid, pid, tid))
        status_message(db, pid, tid, "REQUESTED", call["message"] if call else
                       "I sent the approved request to the simulated scheduling desk. "
                       "It stays pending until the office confirms.")
    return task_detail(db, pid, tid)


def apply_confirmation(db, source):
    pid, payload = source["profile_id"], source["payload"]
    plan = scoped(db, "plans", pid, payload["plan_item_id"])
    task = one(db, "SELECT * FROM tasks WHERE profile_id=? AND plan_item_id=?", (pid, plan["id"]))
    if plan["resolution_event_id"]:
        raise HTTPException(409, "This plan already has a confirmation")
    if source["occurred_at"] > now(db):
        raise HTTPException(422, "Confirmation occurs after the current review clock")
    if task and source["occurred_at"] < task["updated_at"]:
        raise HTTPException(422, "Confirmation precedes the simulated request")
    if datetime.fromisoformat(payload["appointment_at"]) < datetime.fromisoformat(source["occurred_at"]):
        raise HTTPException(422, "Appointment precedes confirmation")
    if task or payload.get("task_id"):
        if not task or task["id"] != payload.get("task_id") or task["state"] != "REQUESTED":
            raise HTTPException(409, "Confirmation must match a requested task and its plan")
        desk = "voice call" if source["source_name"] == VOICE_SOURCE else "simulated scheduling desk"
        audit(db, pid, task["id"], "CONFIRMED", desk, source["external_id"], payload)
        audit(db, pid, task["id"], "RESOLVED", "agent", source["external_id"], {"scope": "appointment arrangement only"})
        db.execute("UPDATE tasks SET resolution_event_id=? WHERE profile_id=? AND id=?", (source["id"], pid, task["id"]))
        status_message(db, pid, task["id"], "CONFIRMED", payload["text"] + " I saved this appointment.", source["id"])
        request = one(db, "SELECT slot_id FROM requests WHERE profile_id=? AND task_id=? AND status='submitted'", (pid, task["id"]))
        if request:
            db.execute("UPDATE requests SET status='confirmed',updated_at=? WHERE task_id=?", (now(db), task["id"]))
            db.execute("UPDATE slots SET status='booked' WHERE id=?", (request["slot_id"],))
    add_memory(db, pid, source, "semantic", "appointment", f'appointment_{plan["id"]}', payload["text"],
               {"appointment_at": payload["appointment_at"]})
    db.execute("UPDATE plans SET resolution_event_id=? WHERE profile_id=? AND id=?", (source["id"], pid, plan["id"]))
