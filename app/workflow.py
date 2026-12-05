"""Deterministic evidence and lifecycle policy for the one supported coordination action."""
from datetime import datetime

from fastapi import HTTPException

from .context import citation
from .store import encode, now, one, rows, scoped, uid


class EvidenceError(ValueError):
    pass


def validate_candidate(candidate, context):
    plan = next((p for p in context["plans"] if p["id"] == candidate.plan_item_id), None)
    if not plan or plan["resolution_event_id"] or plan["action_type"] != candidate.action_type:
        raise EvidenceError("missing_or_inactive_plan")
    source_ids = [ref.id for ref in candidate.evidence]
    sources = context["sources"]
    if len(set(source_ids)) != len(source_ids) or any(sid not in sources for sid in source_ids):
        raise EvidenceError("evidence_outside_retrieval_or_repeated")
    facts = {f["source_id"]: f for f in context["facts"]}
    instructions = [r.id for r in candidate.evidence if r.role == "clinician_instruction"]
    reports = [r.id for r in candidate.evidence if r.role == "patient_report"]
    if instructions != [plan["source_id"]] or not reports:
        raise EvidenceError("missing_instruction_or_patient_report")
    for sid in reports:
        if sid not in facts or facts[sid]["category"] != "symptom" or sources[sid]["type"] != "patient":
            raise EvidenceError("unsupported_symptom_evidence")
    for ref in candidate.evidence:
        if ref.role == "possible_context" and not (
            sources[ref.id]["type"] == "environment" or
            ref.id in facts and facts[ref.id]["category"] in {"clinical_fact", "routine"}
        ):
            raise EvidenceError("unsupported_context_evidence")
    evidence = [citation(context, r.id, r.role) for r in candidate.evidence]
    return plan, evidence


def propose(db, pid, run_id, candidate, context):
    plan, evidence = validate_candidate(candidate, context)
    task = one(db, "SELECT * FROM tasks WHERE profile_id=? AND plan_item_id=?", (pid, plan["id"]))
    if task and (task["state"] != "PROPOSED" or task["evidence"] == evidence):
        return None
    when = now(db)
    report = next(e["excerpt"] for e in evidence if e["role"] == "patient_report")
    summary = f'You reported “{report}” Your care plan says “{plan["instruction"]}” Follow-up is unconfirmed in the available records.'
    uncertainty = "An appointment may have been arranged elsewhere."
    if any(e["role"] == "possible_context" for e in evidence):
        uncertainty += " The additional records provide context. They do not establish what caused the reported symptoms."
    draft = f'My care plan asks me to arrange follow-up by {plan["due_date"]}. I reported “{report}” Could you help schedule the visit?'
    title = "Arrange follow-up"
    if task:
        db.execute("UPDATE tasks SET evidence=?,draft=?,updated_at=? WHERE profile_id=? AND id=?",
                   (encode(evidence), draft, when, pid, task["id"]))
        db.execute("""UPDATE insights SET summary=?,uncertainty=?,evidence=?,originating_run_id=?
                      WHERE profile_id=? AND plan_item_id=?""", (summary, uncertainty, encode(evidence), run_id, pid, plan["id"]))
        insight = one(db, "SELECT id FROM insights WHERE profile_id=? AND plan_item_id=?", (pid,plan["id"]))
        return insight["id"], task["id"]
    iid, tid = uid("ins"), uid("task")
    db.execute("INSERT INTO insights VALUES (?,?,?,?,?,?,?,?,?,?)", (iid, pid, plan["id"], "Follow-up needs confirmation",
               summary, uncertainty, title, encode(evidence), when, run_id))
    db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", (tid, pid, plan["id"], candidate.action_type,
               title, plan["due_date"], "PROPOSED", encode(evidence), draft, run_id, when, when))
    return iid, tid


def audit(db, pid, tid, state, actor, client_id, payload=None):
    aid = uid("action")
    when = now(db)
    db.execute("INSERT INTO actions VALUES (?,?,?,?,?,?,?,?)", (aid, pid, tid, state, actor, when, client_id, encode(payload or {})))
    db.execute("UPDATE tasks SET state=?,updated_at=? WHERE profile_id=? AND id=?", (state, when, pid, tid))
    return aid


def task_detail(db, pid, tid):
    task = scoped(db, "tasks", pid, tid)
    task["actions"] = rows(db, "SELECT * FROM actions WHERE profile_id=? AND task_id=? ORDER BY rowid", (pid, tid))
    return task


def act(db, pid, tid, action, client_id):
    task = task_detail(db, pid, tid)
    if any(a["event_type"] == action and a["client_action_id"] == client_id for a in task["actions"]):
        return task
    if task["state"] != "PROPOSED":
        raise HTTPException(409, "This action requires a proposed task")
    if action == "APPROVED":
        for ref in task["evidence"]:
            if ref["role"] == "patient_report" and not one(db, """SELECT id FROM memory WHERE profile_id=? AND
                    source_id=? AND status='active' AND category='symptom'""", (pid, ref["id"])):
                raise HTTPException(409, "Patient evidence changed. Review the updated report before approving.")
    audit(db, pid, tid, action, "patient", client_id)
    if action == "APPROVED":
        rid = audit(db, pid, tid, "REQUESTED", "simulated scheduling desk", client_id, {"draft": task["draft"]})
        db.execute("UPDATE tasks SET request_id=? WHERE profile_id=? AND id=?", (rid, pid, tid))
    return task_detail(db, pid, tid)


def apply_confirmation(db, source):
    pid, payload = source["profile_id"], source["payload"]
    plan = scoped(db, "plans", pid, payload["plan_item_id"])
    task = one(db, "SELECT * FROM tasks WHERE profile_id=? AND plan_item_id=?", (pid, plan["id"]))
    if plan["resolution_event_id"]:
        raise HTTPException(409, "This plan already has a confirmation")
    if datetime.fromisoformat(payload["appointment_at"]) < datetime.fromisoformat(source["occurred_at"]):
        raise HTTPException(422, "Appointment precedes confirmation")
    if task or payload.get("task_id"):
        if not task or task["id"] != payload.get("task_id") or task["state"] != "REQUESTED":
            raise HTTPException(409, "Confirmation must match a requested task and its plan")
        audit(db, pid, task["id"], "CONFIRMED", "simulated scheduling desk", source["external_id"], payload)
        audit(db, pid, task["id"], "RESOLVED", "agent", source["external_id"], {"scope": "appointment arrangement only"})
        db.execute("UPDATE tasks SET resolution_event_id=? WHERE profile_id=? AND id=?", (source["id"], pid, task["id"]))
    db.execute("UPDATE plans SET resolution_event_id=? WHERE profile_id=? AND id=?", (source["id"], pid, plan["id"]))
