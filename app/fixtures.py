from datetime import UTC, datetime, timedelta

from .access import MEMBERS
from .coordination import seed_directory
from .domain import Event
import re

from .store import MORNING, START, ZONE, add_memory, calendar_offset, encode, insert_event, one, real_offset, shift, utc

PROFILE_DATA = [(pid, member["display_name"], member["household_id"]) for pid, member in MEMBERS.items()]


def fixture(pid, sid, source, name, kind, when, text, **payload):
    return Event(schema_version=1, profile_id=pid, source_type=source, source_name=name,
                 external_id=sid, event_type=kind, occurred_at=when, payload={"text": text, **payload})


def moved(event, days):
    """The same fictional record with its dates moved onto the real calendar."""
    if not days:
        return event
    def spoken(match):
        first, last = (datetime(event.occurred_at.year, 4, int(d)) + timedelta(days=days) for d in (match[1], match[2] or match[1]))
        if not match[2]:
            return f"{first:%B} {first.day}"
        return f"{first:%B} {first.day} to {last.day if last.month == first.month else f'{last:%B} {last.day}'}"
    payload = event.payload.model_copy(update={
        "text": re.sub(r"April (\d{1,2})(?: to (\d{1,2}))?", spoken, event.payload.text),
        "care_plan_items": [i.model_copy(update={"due_date": i.due_date + timedelta(days=days)}) for i in event.payload.care_plan_items],
        "appointment_at": event.payload.appointment_at and datetime.fromisoformat(shift(event.payload.appointment_at.isoformat(), days))})
    return event.model_copy(update={"occurred_at": datetime.fromisoformat(shift(event.occurred_at.isoformat(), days)), "payload": payload})


GRACE_PLAN = "Arrange a follow-up visit with Dr. Rivera if caregiver-reported difficulties with memory or daily functioning increase."
# Changes the clinician's plan names. A report supports the plan only when it contains one of these cues.
GRACE_TRIGGERS = ["repeated questions", "more confused", "trouble remembering", "more medication reminders"]
# Maya's earlier conversations about Grace, replayed on reset in the shape `Service.chat` stores a caregiver message:
# a "Caregiver conversation" source, the user and assistant message rows, and one memory citing that source verbatim.
CAREGIVER_HISTORY = [
    ("hist_g_01", "2026-03-31T18:10:00-04:00", "episodic", "observation", "repeated_questions",
     "Grandma repeated the same questions about dinner several times tonight."),
    ("hist_g_02", "2026-04-02T19:00:00-04:00", "episodic", "observation", "memory_difficulty",
     "Grandma had trouble remembering whether she ate lunch today."),
    ("hist_g_03", "2026-04-04T16:30:00-04:00", "episodic", "observation", "confusion",
     "Grandma was more confused this afternoon than she usually is."),
    ("hist_g_04", "2026-04-06T09:15:00-04:00", "semantic", "preference", "morning_appointments",
     "Grandma is clearest in the mornings, so she prefers morning appointments."),
    ("hist_g_05", "2026-04-07T20:00:00-04:00", "episodic", "observation", "medication_reminders",
     "I'm giving Grandma more medication reminders than I used to."),
    ("hist_g_06", "2026-04-09T12:00:00-04:00", "semantic", "preference", "scheduling",
     "I can't do Thursdays. I'm unavailable to take Grandma to appointments on Thursdays."),
    ("hist_g_07", "2026-04-10T21:00:00-04:00", "episodic", "observation", "repeated_questions_and_confusion",
     "Grandma repeated more questions today, and she was more confused in the late afternoon again."),
    ("hist_g_08", "2026-04-12T20:30:00-04:00", "episodic", "observation", "care_coordination",
     "I'm having a hard time keeping track of everything in Grandma's care."),
]


def replay_caregiver_history(db, days):
    name = f"Caregiver conversation ({MEMBERS['maya']['display_name']})"
    for sid, when, kind, category, key, text in CAREGIVER_HISTORY:
        source, _ = insert_event(db, moved(fixture("grace", sid, "patient", name, "patient_observation", when, text), days), sid)
        mid = add_memory(db, "grace", source, kind, category, key, text, {"frequency": None, "time_window": None}, mid="mem_" + sid)
        reply = ("Got it. I'll remember that preference and use it when arranging appointments." if category == "preference"
                 else "I saved your report in your patient memory. You can inspect its source below.")
        result = encode({"message_id": sid, "reply": reply, "evidence_ids": [], "extracted_memory_ids": [mid],
                         "extraction_status": "processed", "acting_user": "maya"})
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                   (sid, "grace", "user", text, source["occurred_at"], sid, sid, "processed", result))
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                   (sid + "_reply", "grace", "assistant", reply, source["occurred_at"], sid, sid, "processed", result))


GRACE_BASELINE_RHR = [67, 69, 68, 66, 70, 68, 67, 69, 68, 70, 68]


def grace_signals():
    """Signals that are each unremarkable alone: two shift reports from different caregivers and a wearable trend."""
    heart = [(f"2026-04-{day:02d}T07:00:00-04:00", bpm) for day, bpm in enumerate(GRACE_BASELINE_RHR, 1)]
    heart += [("2026-04-12T07:00:00-04:00", 81), ("2026-04-13T07:00:00-04:00", 86)]
    events = [fixture("grace", f"wear_g_rhr_{when[5:10]}", "wearable", "Wrist wearable (Salterra wellness program)",
                      "wearable_observation", when, f"Resting heart rate {bpm} bpm on the morning of April {int(when[8:10])}.",
                      device_id="wrist-grace", observation_type="resting_heart_rate", value=bpm, unit="bpm")
              for when, bpm in heart]
    events += [
        fixture("grace", "visit_g_evening_0412", "care_team", "Salterra at Dunedin · Evening caregiver", "visit_report",
                "2026-04-12T20:30:00-04:00",
                "End-of-visit report, evening shift (Devon Price, 3 to 11 PM). Grace ate about a quarter of her dinner and "
                "declined her evening snack, which is less than usual for her. Drank about half a cup of tea. Calm and "
                "pleasant; no falls. In bed by 9 PM."),
        fixture("grace", "visit_g_morning_0413", "care_team", "Salterra at Dunedin · Morning caregiver", "visit_report",
                "2026-04-13T14:45:00-04:00",
                "End-of-visit report, morning shift (Ana Torres, 7 AM to 3 PM). Grace seemed more confused than usual this "
                "morning. She asked twice what day it was and needed reminders to finish getting dressed. Took her morning "
                "medications with prompting. No falls; walked to the dining room with her walker."),
    ]
    return events


def pollen(pid, when):
    return fixture(pid, f"pollen-{when[:16]}", "environment", "Simulated regional feed", "environment_observation",
                   when, "High tree pollen reported for the synthetic New York region.")


def morning_environment(db, when):
    injected = []
    for pid, sid in [("sarah", "env_a_pollen"), ("daniel", "env_b_pollen")]:
        source, created = insert_event(db, pollen(pid, when), sid)
        if created:
            injected.append(source["id"])
    return injected


def seed(db, variant="main", demo=True, only=None, calendar="fixed"):
    """Reset the whole owned store, or with `only`, add just those missing members and their fixtures."""
    # Called only for an owned store. Foreign keys keep the reset ordered and transactional.
    if only is None:
        for table in ("calendar", "voice_calls", "requests", "tool_calls", "slots", "providers", "actions", "tasks", "insights", "runs", "messages", "memory", "plans", "sources", "profiles", "settings"):
            db.execute(f"DELETE FROM {table}")
        db.execute("INSERT INTO calendar VALUES (1,?)", (real_offset() if demo and calendar == "real" else 0,))
        db.execute("INSERT INTO settings VALUES (1,?,?,?)", (shift(START, calendar_offset(db)), variant, "demo" if demo else "wall"))
        seed_directory(db)
    days = calendar_offset(db)
    members = set(only or (pid for pid, _, _ in PROFILE_DATA))
    for pid, name, home in PROFILE_DATA:
        if pid not in members:
            continue
        next_review = shift(MORNING, days) if demo else (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
        db.execute("INSERT INTO profiles VALUES (?,?,?,?,?,?,0)", (pid, home, name, "America/New_York",
                   "New York", next_review))
    events = [
        fixture("sarah", "rec_a_allergy", "ehr", "Hospital A / Allergy", "clinical_fact",
                "2026-03-12T10:00:00-04:00", "Allergy testing documented tree pollen sensitivity."),
        fixture("sarah", "rec_a_pcp", "ehr", "Primary care clinic", "clinical_encounter",
                "2026-04-10T11:00:00-04:00", "Routine primary care visit. No follow-up confirmation in this snapshot."),
        fixture("daniel", "rec_b_wellness", "ehr", "Family medicine clinic", "clinical_encounter",
                "2026-04-09T10:00:00-04:00", "Annual wellness visit. Discussed regular physical activity."),
        fixture("emma", "rec_c_wellchild", "ehr", "Pediatric clinic", "clinical_encounter",
                "2026-03-30T15:00:00-04:00", "Well-child visit. Growth on track and immunizations up to date."),
        fixture("ruth", "rec_d_cardiology", "ehr", "Cardiology clinic", "clinical_fact",
                "2026-04-02T09:30:00-04:00", "Hypertension managed with lisinopril. Check blood pressure at home weekly."),
        fixture("ruth", "wear_d_sleep", "wearable", "Oura Ring", "wearable_observation", "2026-04-13T07:00:00-04:00",
                "Sleep duration 6.1 hours for the night of April 12 to 13.", device_id="oura-ruth",
                observation_type="sleep_duration", value=6.1, unit="h"),
        fixture("ruth", "wear_d_heart", "wearable", "Apple Watch", "wearable_observation", "2026-04-13T08:00:00-04:00",
                "Resting heart rate 64 bpm on the morning of April 13.", device_id="apple-watch-ruth",
                observation_type="resting_heart_rate", value=64, unit="bpm"),
    ]
    events += [
        fixture("maya", "rec_m_physical", "ehr", "Oakwood Family Practice", "clinical_encounter",
                "2026-01-15T09:00:00-05:00", "Annual physical. No chronic conditions documented."),
        fixture("leo", "rec_l_wellchild", "ehr", "Pediatric clinic", "clinical_encounter",
                "2026-02-03T16:00:00-05:00", "Well-child visit. Immunizations up to date."),
        fixture("grace", "rec_r_pcp", "ehr", "Oakwood Family Practice", "clinical_fact", "2026-02-20T10:00:00-05:00",
                "Primary care provider: Dr. Elena Rivera, Oakwood Family Practice. Established diagnosis: Alzheimer's disease. "
                "Resides at Salterra at Dunedin."),
        fixture("grace", "rec_r_visit", "ehr", "Oakwood Family Practice", "care_plan", "2026-04-03T10:30:00-04:00",
                "Outpatient visit with Dr. Elena Rivera. Alzheimer's disease, resides at Salterra at Dunedin, with her granddaughter Maya helping coordinate care. "
                "Plan: family to monitor changes in memory and daily functioning. Contact the clinic to arrange a follow-up "
                "visit if caregiver-reported difficulties increase.",
                care_plan_items=[dict(external_item_id="memory-followup-1", action_type="arrange_followup",
                                      instruction=GRACE_PLAN, due_date="2026-04-21", trigger_conditions=GRACE_TRIGGERS)]),
    ]
    events += grace_signals()
    if variant != "no_care_plan":
        events.append(fixture("sarah", "rec_a_discharge", "ehr", "Hospital B / Emergency", "care_plan",
                      "2026-04-08T14:00:00-04:00", "Treated for asthma exacerbation. Arrange follow-up within 7 calendar days. Contact the care team if nighttime symptoms return.",
                      care_plan_items=[dict(external_item_id="followup-1", action_type="arrange_followup",
                      instruction="Arrange follow-up within 7 calendar days.", due_date="2026-04-15",
                      trigger_conditions=["nighttime symptoms return"])]))
    for event in (e for e in events if e.profile_id in members):
        insert_event(db, moved(event, days), event.external_id)
    for pid, sid, text in [("sarah", "msg_a_run", "I've started running outside most mornings lately."),
                           ("daniel", "msg_b_read", "I read a book every evening before bed."),
                           ("emma", "msg_c_soccer", "I play soccer after school on Tuesdays."),
                           ("ruth", "msg_d_walk", "I walk around the block after lunch most days."),
                           ("maya", "msg_m_yoga", "I do yoga on Saturday mornings."),
                           ("leo", "msg_l_chess", "I go to chess club on Thursdays.")]:
        if pid not in members:
            continue
        ev = moved(fixture(pid, sid, "patient", "Patient conversation", "patient_observation", "2026-04-11T18:00:00-04:00", text), days)
        source, _ = insert_event(db, ev, sid)
        mid = add_memory(db, pid, source, "semantic", "routine", "regular_activity", text, {"extraction": "seeded"}, mid="mem_"+sid)
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                   (sid, pid, "user", text, source["occurred_at"], sid, sid, "seeded", encode({"extracted_memory_ids":[mid]})))
    if "grace" in members:
        replay_caregiver_history(db, days)
    if variant == "followup_confirmed" and only is None:
        plan = one(db, "SELECT id FROM plans WHERE profile_id='sarah'")
        ev = fixture("sarah", "provider_a_existing", "mock_provider", "Simulated scheduling desk", "provider_confirmation",
                     START, "Appointment confirmed for April 15 at 10:30 Eastern.", plan_item_id=plan["id"],
                     appointment_at="2026-04-15T10:30:00-04:00")
        record, _ = insert_event(db, moved(ev, days), ev.external_id)
        db.execute("UPDATE plans SET resolution_event_id=? WHERE profile_id=? AND id=?", (record["id"], "sarah", plan["id"]))
    db.execute(f"UPDATE profiles SET dirty=0 WHERE id IN ({','.join('?' * len(members))})", tuple(members))


# A synthetic upstream clinical feed. Records become available at their timestamp and are pulled by `sync`,
# from both the scheduled worker and the presenter control, through the same idempotent ingestion path.
UPSTREAM = []


def upstream_due(clock, days=0):
    """Synthetic upstream records whose timestamp is at or before the current clock."""
    return [e for e in (moved(e, days) for e in UPSTREAM) if utc(e.occurred_at) <= clock]
