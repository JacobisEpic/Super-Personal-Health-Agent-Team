"""Synthetic provider, insurance and scheduling tools for the appointment workflow.

Each tool takes a patient the caller already authorized, validates its inputs, records its result in `tool_calls`
and returns plain data. Eligibility and network checks are separate simulated results; nothing is a real integration.
"""
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException

from . import clock
from .access import MEMBERS, relationship
from .store import anchor, encode, now, one, rows, scoped, uid

ZONE = clock.ZONE
PROVIDERS = {
    "prov_rivera": {"name": "Dr. Elena Rivera", "practice": "Riverside Primary Care", "specialty": "Primary care",
                    "provider_ref": "SYN-NPI-1001", "networks": ["synthetic-silver-hmo", "synthetic-ppo"], "record": "rec_r_pcp"},
    "prov_chen": {"name": "Dr. Lily Chen", "practice": "Primary care clinic", "specialty": "Primary care",
                  "provider_ref": "SYN-NPI-1002", "networks": ["synthetic-ppo"], "record": "rec_a_pcp"},
}
PCP = {"raj": "prov_rivera", "maya": "prov_rivera"}
# A structured stand-in for an insurance card on file. A card does not establish eligibility or network status.
COVERAGE = {
    "raj": {"plan_id": "synthetic-silver-hmo", "plan_name": "Synthetic Medicare Advantage Silver HMO",
            "member_ref": "SYN-RP-48213"},
    "maya": {"plan_id": "synthetic-ppo", "plan_name": "Synthetic Commercial PPO", "member_ref": "SYN-MP-30577"},
    "sarah": {"plan_id": "synthetic-ppo", "plan_name": "Synthetic Commercial PPO", "member_ref": "SYN-SM-77120"},
}
# (slot, provider, business days after the anchor date, local time). Openings are always on future weekdays.
SLOTS = [("slot_rv_1", "prov_rivera", 3, time(15, 30)), ("slot_rv_2", "prov_rivera", 4, time(9)),
         ("slot_rv_3", "prov_rivera", 5, time(8, 30)), ("slot_rv_4", "prov_rivera", 7, time(13)),
         ("slot_ch_1", "prov_chen", 2, time(10, 30)), ("slot_ch_2", "prov_chen", 2, time(16))]
READ_TOOLS = ("get_primary_care_provider", "get_insurance_coverage", "check_eligibility", "check_network",
              "get_scheduling_preferences", "find_appointments")


def business_day(day, n):
    while n:
        day += timedelta(days=1)
        n -= day.weekday() < 5
    return day


def slots(start):
    day = clock.local(start).date()
    return [(sid, provider, datetime.combine(business_day(day, n), at, ZONE).isoformat()) for sid, provider, n, at in SLOTS]


def coverage_end(db):
    """Synthetic cards stay valid through the end of the calendar year that is 90 days past the scenario anchor."""
    return date((clock.local(anchor(db)) + timedelta(days=90)).year, 12, 31).isoformat()


def seed_directory(db, start):
    db.executemany("INSERT INTO providers VALUES (?, 'online')", [(p,) for p in PROVIDERS])
    db.executemany("INSERT INTO slots VALUES (?,?,?,'open')", slots(start))


def label(when):
    t = datetime.fromisoformat(when).astimezone(ZONE)
    return f"{t:%A}, {t:%B} {t.day} at {t:%I:%M %p}".replace(" 0", " ")


def record(db, pid, tid, actor, tool, arguments, result):
    db.execute("INSERT INTO tool_calls VALUES (?,?,?,?,?,?,?,?)",
               (uid("tool"), pid, tid, actor, tool, encode(arguments), encode(result), now(db)))
    return result


def open_task(db, pid, tid):
    task = scoped(db, "tasks", pid, tid)
    if task["action_type"] != "arrange_followup":
        raise HTTPException(409, "This task does not support appointment coordination")
    return task


def get_primary_care_provider(db, pid):
    provider = PROVIDERS.get(PCP.get(pid))
    if not provider:
        return {"status": "not_found"}
    source = one(db, "SELECT id FROM sources WHERE profile_id=? AND id=?", (pid, provider["record"]))
    return {"status": "found", "provider_id": PCP[pid], **{k: provider[k] for k in ("name", "practice", "specialty", "provider_ref")},
            "source_id": source["id"] if source else None}


def get_insurance_coverage(db, pid):
    plan = COVERAGE.get(pid)
    if not plan:
        return {"status": "missing"}
    return {"status": "on_file", "plan_id": plan["plan_id"], "plan_name": plan["plan_name"],
            "member_ref_masked": "•••• " + plan["member_ref"][-4:], "simulated": True}


def check_eligibility(db, pid, on_date):
    plan = COVERAGE.get(pid)
    if not plan:
        return {"status": "unknown", "reason": "No insurance information on file", "simulated": True}
    active = on_date <= coverage_end(db)
    return {"status": "active" if active else "inactive", "as_of": on_date, "simulated": True}


def check_network(db, pid, provider_id):
    plan = COVERAGE.get(pid)
    if not plan or provider_id not in PROVIDERS:
        return {"status": "unknown", "simulated": True}
    inside = plan["plan_id"] in PROVIDERS[provider_id]["networks"]
    return {"status": "in_network" if inside else "out_of_network", "simulated": True}


def get_scheduling_preferences(db, pid):
    return [{"memory_id": m["id"], "content": m["content"], "canonical_key": m["canonical_key"], "source_id": m["source_id"],
             "reported_by": m["source_type"]}
            for m in rows(db, """SELECT * FROM memory WHERE profile_id=? AND category='preference' AND status='active'
                              ORDER BY observed_at DESC""", (pid,))]


def find_appointments(db, pid, provider_id, due_date, preferences):
    status = one(db, "SELECT status FROM providers WHERE id=?", (provider_id,))
    if not status or status["status"] != "online":
        return {"status": "provider_unavailable", "options": []}
    wants = " ".join(p["content"].lower() for p in preferences)
    morning = "morning" in wants and "not morning" not in wants
    options = []
    for slot in rows(db, "SELECT * FROM slots WHERE provider_id=? AND status='open' ORDER BY starts_at", (provider_id,)):
        start = datetime.fromisoformat(slot["starts_at"])
        if start <= datetime.fromisoformat(now(db)) or start.date().isoformat() > due_date:
            continue
        match = morning and start.astimezone(ZONE).hour < 12
        options.append({"slot_id": slot["id"], "starts_at": slot["starts_at"], "label": label(slot["starts_at"]),
                        "matches_preference": match})
    options.sort(key=lambda o: not o["matches_preference"])
    return {"status": "available" if options else "none_available", "options": options}


def coordinate(db, pid, tid, actor):
    """Run the read-only tools in a fixed, bounded order and persist each result."""
    task = open_task(db, pid, tid)
    today = datetime.fromisoformat(now(db)).astimezone(ZONE).date().isoformat()
    provider = record(db, pid, tid, actor, "get_primary_care_provider", {}, get_primary_care_provider(db, pid))
    coverage = record(db, pid, tid, actor, "get_insurance_coverage", {}, get_insurance_coverage(db, pid))
    eligibility = record(db, pid, tid, actor, "check_eligibility", {"on_date": today}, check_eligibility(db, pid, today))
    if provider["status"] != "found":
        return {"status": "no_provider", "provider": provider, "coverage": coverage, "eligibility": eligibility, "options": []}
    pid_arg = {"provider_id": provider["provider_id"]}
    network = record(db, pid, tid, actor, "check_network", pid_arg, check_network(db, pid, provider["provider_id"]))
    preferences = record(db, pid, tid, actor, "get_scheduling_preferences", {}, get_scheduling_preferences(db, pid))
    found = record(db, pid, tid, actor, "find_appointments", {**pid_arg, "due_date": task["due_date"]},
                   find_appointments(db, pid, provider["provider_id"], task["due_date"], preferences))
    return {"status": found["status"], "task_id": tid, "provider": provider, "coverage": coverage, "eligibility": eligibility,
            "network": network, "preferences": preferences, "options": found["options"]}


def prepare_request(db, pid, tid, actor, slot_id):
    """Prepare the exact request the user will review. Changing the slot changes the task revision."""
    task = open_task(db, pid, tid)
    if task["state"] != "PROPOSED":
        raise HTTPException(409, "A request can only be prepared for a proposed task")
    provider = get_primary_care_provider(db, pid)
    slot = one(db, "SELECT * FROM slots WHERE id=?", (slot_id,))
    if provider["status"] != "found" or not slot or slot["provider_id"] != provider["provider_id"]:
        raise HTTPException(422, "Choose an appointment option returned for this patient's provider")
    if (slot["status"] != "open" or datetime.fromisoformat(slot["starts_at"]).date().isoformat() > task["due_date"]
            or datetime.fromisoformat(slot["starts_at"]) <= datetime.fromisoformat(now(db))):
        raise HTTPException(409, "That appointment time is no longer available. Check availability again.")
    coverage = get_insurance_coverage(db, pid)
    plan = scoped(db, "plans", pid, task["plan_item_id"])
    who = MEMBERS[actor]["display_name"] + ("" if actor == pid else f" ({relationship(actor, pid).replace('_', ' ')})")
    shared = {"patient": MEMBERS[pid]["display_name"], "provider": f'{provider["name"]}, {provider["practice"]}',
              "appointment": label(slot["starts_at"]), "reason": plan["instruction"],
              "insurance": f'{coverage["plan_name"]}, member {coverage["member_ref_masked"]}' if coverage["status"] == "on_file"
              else "Not provided (no insurance information on file)", "requested_by": who}
    draft = (f'Request a visit for {shared["patient"]} with {shared["provider"]} on {shared["appointment"]}. '
             f'Reason: {shared["reason"]} Insurance: {shared["insurance"]}. Requested by {shared["requested_by"]}.')
    when = now(db)
    db.execute("""INSERT INTO requests VALUES (?,?,?,?,?,?,'prepared',?,?) ON CONFLICT(task_id) DO UPDATE SET
                  provider_id=excluded.provider_id, slot_id=excluded.slot_id, starts_at=excluded.starts_at,
                  shared=excluded.shared, status='prepared', updated_at=excluded.updated_at""",
               (tid, pid, provider["provider_id"], slot_id, slot["starts_at"], encode(shared), when, when))
    db.execute("UPDATE tasks SET draft=?,updated_at=? WHERE profile_id=? AND id=?", (draft, when, pid, tid))
    record(db, pid, tid, actor, "prepare_appointment_request", {"slot_id": slot_id}, {"status": "prepared", "shared": shared})
    return shared


def submit_request(db, pid, tid, actor, dial=None):
    """Called only from an approval. Rechecks availability so a changed slot requires a new review.
    `dial` places the approved request by phone; it runs after every check and before any write."""
    request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, tid))
    if not request:
        return None
    provider = one(db, "SELECT status FROM providers WHERE id=?", (request["provider_id"],))
    if provider["status"] != "online":
        record(db, pid, tid, actor, "submit_appointment_request", {"slot_id": request["slot_id"]}, {"status": "provider_unavailable"})
        raise HTTPException(503, "The simulated provider is unavailable. Nothing was submitted; try again shortly.")
    slot = one(db, "SELECT status, starts_at FROM slots WHERE id=?", (request["slot_id"],))
    if slot["status"] != "open" or datetime.fromisoformat(slot["starts_at"]) <= datetime.fromisoformat(now(db)):
        db.execute("UPDATE requests SET status='stale' WHERE task_id=?", (tid,))
        raise HTTPException(409, "That appointment time is no longer available. Choose another option and review again.")
    call = dial(request) if dial else None
    db.execute("UPDATE slots SET status='held' WHERE id=?", (request["slot_id"],))
    db.execute("UPDATE requests SET status='submitted',updated_at=? WHERE task_id=?", (now(db), tid))
    record(db, pid, tid, actor, "submit_appointment_request", {"slot_id": request["slot_id"]},
           {"status": "submitted", **({"transport": "voice", "call": call["state"]} if call else {})})
    return {**request, "call": call}


def visit_summary(db, pid, tid):
    """A source-backed summary of what is already recorded. It does not diagnose or add new clinical claims."""
    task = open_task(db, pid, tid)
    request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, tid))
    plan = scoped(db, "plans", pid, task["plan_item_id"])
    items = [{"section": "Reason for visit", "text": plan["instruction"], "source_id": plan["source_id"]}]
    for m in rows(db, """SELECT m.*, s.source_name FROM memory m JOIN sources s ON s.id=m.source_id AND s.profile_id=m.profile_id
                       WHERE m.profile_id=? AND m.status='active' AND m.category != 'appointment' AND m.observed_at<=?
                       ORDER BY m.observed_at DESC LIMIT 12""", (pid, now(db))):
        section = {"clinical": "Recent records", "episodic": "Reported observations"}.get(m["kind"], "Preferences and routines")
        items.append({"section": section, "text": m["content"], "source_id": m["source_id"], "source_name": m["source_name"]})
    return {"patient": MEMBERS[pid]["display_name"], "task_state": task["state"],
            "appointment": label(request["starts_at"]) if request else None, "items": items,
            "disclaimer": "Prepared from available synthetic records for discussion with the clinician. Not a diagnosis or treatment plan."}
