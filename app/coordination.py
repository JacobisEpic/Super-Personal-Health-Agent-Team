"""Synthetic provider, insurance and scheduling tools for the appointment workflow.

Each tool takes a patient the caller already authorized, validates its inputs, records its result in `tool_calls`
and returns plain data. Eligibility and network checks are separate simulated results; nothing is a real integration.
"""
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .access import MEMBERS, relationship
from .store import calendar_offset, encode, now, one, rows, scoped, shift, uid

ZONE = ZoneInfo("America/New_York")
PROVIDERS = {
    "prov_rivera": {"name": "Dr. Elena Rivera", "practice": "Riverside Primary Care", "specialty": "Primary care",
                    "provider_ref": "SYN-NPI-1001", "networks": ["synthetic-silver-hmo", "synthetic-ppo"], "record": "rec_r_pcp"},
    "prov_chen": {"name": "Dr. Lily Chen", "practice": "Primary care clinic", "specialty": "Primary care",
                  "provider_ref": "SYN-NPI-1002", "networks": ["synthetic-ppo"], "record": "rec_a_pcp"},
}
PCP = {"grace": "prov_rivera", "emily": "prov_rivera"}
# A structured stand-in for an insurance card on file. A card does not establish eligibility or network status.
COVERAGE = {
    "grace": {"plan_id": "synthetic-silver-hmo", "plan_name": "Synthetic Medicare Advantage Silver HMO",
            "member_ref": "SYN-GS-48213", "coverage_end": "2026-12-31"},
    "emily": {"plan_id": "synthetic-ppo", "plan_name": "Synthetic Commercial PPO", "member_ref": "SYN-ES-30577", "coverage_end": "2026-12-31"},
    "sarah": {"plan_id": "synthetic-ppo", "plan_name": "Synthetic Commercial PPO", "member_ref": "SYN-SM-77120", "coverage_end": "2026-12-31"},
}
SLOTS = [("slot_rv_1", "prov_rivera", "2026-04-16T15:30:00-04:00"), ("slot_rv_2", "prov_rivera", "2026-04-17T09:00:00-04:00"),
         ("slot_rv_3", "prov_rivera", "2026-04-20T08:30:00-04:00"), ("slot_rv_4", "prov_rivera", "2026-04-22T13:00:00-04:00"),
         ("slot_ch_1", "prov_chen", "2026-04-15T10:30:00-04:00"), ("slot_ch_2", "prov_chen", "2026-04-15T16:00:00-04:00")]
# Days a caregiver or patient has said they cannot do, read from remembered scheduling preferences. No calendar is
# connected and none is queried: the only source is what was said in conversation, cited by its memory.
UNAVAILABLE = re.compile(r"\b(unavailable|not available|can(?:not|'t|’t| not)|busy|(?:not|isn't|isn’t|aren't|aren’t) free)\b", re.I)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
READ_TOOLS = ("get_primary_care_provider", "get_insurance_coverage", "check_eligibility", "check_network",
              "get_scheduling_preferences", "find_appointments")


def seed_directory(db):
    db.executemany("INSERT INTO providers VALUES (?, 'online')", [(p,) for p in PROVIDERS])
    days = calendar_offset(db)
    db.executemany("INSERT INTO slots VALUES (?,?,?,'open')", [(sid, provider, shift(at, days)) for sid, provider, at in SLOTS])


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
    active = on_date <= shift(plan["coverage_end"], calendar_offset(db))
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


def get_calendar_conflicts(db, pid, earliest, latest):
    """Whole days between two dates that a remembered statement rules out, each citing the memory it came from."""
    busy = []
    for memory in get_scheduling_preferences(db, pid):
        days = {i for clause in re.split(r"[.;,]|\bbut\b", memory["content"]) if UNAVAILABLE.search(clause)
                for i, name in enumerate(WEEKDAYS) if re.search(rf"\b{name}s?\b", clause, re.I)}
        day = earliest
        while day <= latest:
            if day.weekday() in days:
                start = datetime.combine(day, time(0), ZONE)
                busy.append({"starts_at": start.isoformat(), "ends_at": (start + timedelta(days=1)).isoformat(),
                             "label": f"{day:%A}, {day:%B} {day.day} (all day)", "reason": memory["content"],
                             "memory_id": memory["memory_id"], "source_id": memory["source_id"]})
            day += timedelta(days=1)
    busy.sort(key=lambda b: b["starts_at"])
    return {"status": "from_memory" if busy else "none_on_file", "busy": busy}


def scheduling_constraints(db, pid, task):
    """The bounds a caregiver can authorize instead of one exact time: the provider on record, the clinical deadline,
    weekday mornings, and the busy times on the calendar. Bookable days start after both the review clock and today."""
    today = datetime.fromisoformat(now(db)).astimezone(ZONE).date()
    if calendar_offset(db):
        today = max(today, datetime.now(ZONE).date())
    earliest, latest = today + timedelta(days=1), date.fromisoformat(task["due_date"])
    calendar = get_calendar_conflicts(db, pid, earliest, latest)
    return {"earliest_date": earliest.isoformat(), "latest_date": latest.isoformat(), "weekdays_only": True,
            "earliest_time": "08:00", "latest_time": "12:00", "calendar": calendar["status"],
            "busy": [{k: b[k] for k in ("starts_at", "ends_at", "label")} for b in calendar["busy"]],
            "label": f"a weekday morning (8:00 AM to 12:00 PM) from {earliest:%A}, {earliest:%B} {earliest.day} "
                     f"through {latest:%A}, {latest:%B} {latest.day}, {latest.year}"}, calendar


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
    constraints, calendar = scheduling_constraints(db, pid, task)
    record(db, pid, tid, actor, "get_calendar_conflicts", {k: constraints[k] for k in ("earliest_date", "latest_date")}, calendar)
    plan = scoped(db, "plans", pid, task["plan_item_id"])
    return {"status": found["status"], "task_id": tid, "provider": provider, "coverage": coverage, "eligibility": eligibility,
            "network": network, "preferences": preferences, "options": found["options"], "calendar": calendar,
            "constraints": constraints, "follow_up": {"instruction": plan["instruction"], "due_date": task["due_date"]}}


def prepare_request(db, pid, tid, actor, slot_id=None):
    """With `slot_id` None the request authorizes any time inside the scheduling constraints instead of one exact time.
    Prepare the exact request the user will review. Changing the slot changes the task revision."""
    task = open_task(db, pid, tid)
    if task["state"] != "PROPOSED":
        raise HTTPException(409, "A request can only be prepared for a proposed task")
    provider = get_primary_care_provider(db, pid)
    slot = one(db, "SELECT * FROM slots WHERE id=?", (slot_id,)) if slot_id else None
    if provider["status"] != "found" or (slot_id and (not slot or slot["provider_id"] != provider["provider_id"])):
        raise HTTPException(422, "Choose an appointment option returned for this patient's provider")
    if slot and (slot["status"] != "open" or datetime.fromisoformat(slot["starts_at"]).date().isoformat() > task["due_date"]):
        raise HTTPException(409, "That appointment time is no longer available. Check availability again.")
    constraints = None if slot else scheduling_constraints(db, pid, task)[0]
    if constraints and constraints["earliest_date"] > constraints["latest_date"]:
        raise HTTPException(409, "The follow-up deadline has passed, so no time can be authorized. Choose an exact appointment instead.")
    coverage = get_insurance_coverage(db, pid)
    plan = scoped(db, "plans", pid, task["plan_item_id"])
    who = MEMBERS[actor]["display_name"] + ("" if actor == pid else f" ({relationship(actor, pid).replace('_', ' ')})")
    shared = {"patient": MEMBERS[pid]["display_name"], "provider": f'{provider["name"]}, {provider["practice"]}',
              "appointment": label(slot["starts_at"]) if slot else constraints["label"], "reason": plan["instruction"],
              "preferences": [p["content"] for p in get_scheduling_preferences(db, pid)],
              "insurance": f'{coverage["plan_name"]}, member {coverage["member_ref_masked"]}' if coverage["status"] == "on_file"
              else "Not provided (no insurance information on file)", "requested_by": who}
    draft = (f'Request a visit for {shared["patient"]} with {shared["provider"]} on {shared["appointment"]}. '
             f'Reason: {shared["reason"]} Insurance: {shared["insurance"]}. Requested by {shared["requested_by"]}.')
    if constraints:
        shared["constraints"] = constraints
        busy = "; ".join(b["label"] for b in constraints["busy"])
        draft = (f'Arrange a visit for {shared["patient"]} with {shared["provider"]} on {shared["appointment"]}'
                 + (f', except when {shared["patient"]} is unavailable: {busy}' if busy else "")
                 + f'. Reason: {shared["reason"]} Insurance: {shared["insurance"]}. Requested by {shared["requested_by"]}. '
                 "A time outside these limits needs approval again before it is booked.")
    when = now(db)
    db.execute("""INSERT INTO requests VALUES (?,?,?,?,?,?,'prepared',?,?) ON CONFLICT(task_id) DO UPDATE SET
                  provider_id=excluded.provider_id, slot_id=excluded.slot_id, starts_at=excluded.starts_at,
                  shared=excluded.shared, status='prepared', updated_at=excluded.updated_at""",
               (tid, pid, provider["provider_id"], slot_id, slot and slot["starts_at"], encode(shared), when, when))
    db.execute("UPDATE tasks SET draft=?,updated_at=? WHERE profile_id=? AND id=?", (draft, when, pid, tid))
    record(db, pid, tid, actor, "prepare_appointment_request", {"slot_id": slot_id} if slot else {"mode": "constraints"},
           {"status": "prepared", "shared": shared})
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
    slot = one(db, "SELECT status FROM slots WHERE id=?", (request["slot_id"],))
    if request["shared"].get("constraints") and not request["starts_at"]:
        slot = {"status": "open"}  # No single time is held: the office picks one inside the authorized constraints.
    if slot["status"] != "open":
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
            "appointment": label(request["starts_at"]) if request and request["starts_at"] else None, "items": items,
            "disclaimer": "Prepared from available synthetic records for discussion with the clinician. Not a diagnosis or treatment plan."}
