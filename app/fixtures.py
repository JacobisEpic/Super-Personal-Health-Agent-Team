from datetime import date, datetime, time, timedelta

from . import clock
from .access import MEMBERS
from .coordination import seed_directory
from .domain import Event
from .store import add_memory, anchor, encode, insert_event, one, utc, utcnow

PROFILE_DATA = [(pid, member["display_name"], member["household_id"]) for pid, member in MEMBERS.items()]


def scenario_day(start):
    """The local calendar date the scenario is anchored to (the date of the last reset)."""
    return clock.local(start).date()


def at(start, days, hour, minute=0):
    """Local wall time `days` from the anchor date, as an ISO string with its UTC offset."""
    return datetime.combine(scenario_day(start) + timedelta(days=days), time(hour, minute), clock.ZONE).isoformat()


def recent(start, hour, minute=0):
    """The latest occurrence of a local time at or before the anchor, so same-day readings are never in the future."""
    when = at(start, 0, hour, minute)
    return when if datetime.fromisoformat(when) <= start else at(start, -1, hour, minute)


def morning(start):
    """The next-morning checkpoint: 8 a.m. Eastern on the day after the anchor."""
    return utc(datetime.fromisoformat(at(start, 1, 8)))


def day_label(value):
    d = value if isinstance(value, date) and not isinstance(value, datetime) else clock.local(value).date()
    return f"{d:%B} {d.day}"


def night_label(morning_of):
    end = clock.local(morning_of).date()
    begin = end - timedelta(days=1)
    return f"{day_label(begin)} to {end.day if begin.month == end.month else day_label(end)}"


def fixture(pid, sid, source, name, kind, when, text, **payload):
    return Event(schema_version=1, profile_id=pid, source_type=source, source_name=name,
                 external_id=sid, event_type=kind, occurred_at=when, payload={"text": text, **payload})


def pollen(pid, when):
    """One observation per minute of demo time, so repeated injections within a minute are replays."""
    minute = datetime.fromisoformat(when).replace(second=0, microsecond=0).isoformat()
    return fixture(pid, f"pollen-{minute[:16]}", "environment", "Simulated regional feed", "environment_observation",
                   minute, "High tree pollen reported for the synthetic New York region.")


def morning_environment(db, when):
    injected = []
    for pid, sid in [("sarah", "env_a_pollen"), ("daniel", "env_b_pollen")]:
        source, created = insert_event(db, pollen(pid, when), sid)
        if created:
            injected.append(source["id"])
    return injected


def seed(db, variant="main", demo=True, only=None):
    """Reset the whole owned store, or with `only`, add just those missing members and their fixtures."""
    # Called only for an owned store. Foreign keys keep the reset ordered and transactional.
    if only is None:
        for table in ("voice_calls", "requests", "tool_calls", "slots", "providers", "actions", "tasks", "insights", "runs", "messages", "memory", "plans", "sources", "profiles", "settings"):
            db.execute(f"DELETE FROM {table}")
        start = utcnow()
        db.execute("INSERT INTO settings (singleton,clock,variant,mode,anchor,set_at) VALUES (1,?,?,?,?,?)",
                   (start, variant, "demo" if demo else "wall", start, start))
        seed_directory(db, datetime.fromisoformat(start))
    start = anchor(db)
    START = start.isoformat()
    members = set(only or (pid for pid, _, _ in PROFILE_DATA))
    for pid, name, home in PROFILE_DATA:
        if pid not in members:
            continue
        next_review = morning(start) if demo else (clock.real_now() + timedelta(minutes=1)).isoformat()
        db.execute("INSERT INTO profiles VALUES (?,?,?,?,?,?,0)", (pid, home, name, "America/New_York",
                   "New York", next_review))
    sleep, heart, steps = recent(start, 7), recent(start, 8), recent(start, 20)
    events = [
        fixture("sarah", "rec_a_allergy", "ehr", "Hospital A / Allergy", "clinical_fact",
                at(start, -32, 10), "Allergy testing documented tree pollen sensitivity."),
        fixture("sarah", "rec_a_pcp", "ehr", "Primary care clinic", "clinical_encounter",
                at(start, -3, 11), "Routine primary care visit. No follow-up confirmation in this snapshot."),
        fixture("daniel", "rec_b_wellness", "ehr", "Family medicine clinic", "clinical_encounter",
                at(start, -4, 10), "Annual wellness visit. Discussed regular physical activity."),
        fixture("emma", "rec_c_wellchild", "ehr", "Pediatric clinic", "clinical_encounter",
                at(start, -14, 15), "Well-child visit. Growth on track and immunizations up to date."),
        fixture("ruth", "rec_d_cardiology", "ehr", "Cardiology clinic", "clinical_fact",
                at(start, -11, 9, 30), "Hypertension managed with lisinopril. Check blood pressure at home weekly."),
        fixture("ruth", "wear_d_sleep", "wearable", "Oura Ring", "wearable_observation", sleep,
                f"Sleep duration 6.1 hours for the night of {night_label(sleep)}.", device_id="oura-ruth",
                observation_type="sleep_duration", value=6.1, unit="h"),
        fixture("ruth", "wear_d_heart", "wearable", "Apple Watch", "wearable_observation", heart,
                f"Resting heart rate 64 bpm on the morning of {day_label(heart)}.", device_id="apple-watch-ruth",
                observation_type="resting_heart_rate", value=64, unit="bpm"),
    ]
    events += [
        fixture("maya", "rec_m_physical", "ehr", "Riverside Primary Care", "clinical_encounter",
                at(start, -88, 9), "Annual physical. No chronic conditions documented."),
        fixture("leo", "rec_l_wellchild", "ehr", "Pediatric clinic", "clinical_encounter",
                at(start, -69, 16), "Well-child visit. Immunizations up to date."),
        fixture("raj", "rec_r_pcp", "ehr", "Riverside Primary Care", "clinical_fact", at(start, -52, 10),
                "Primary care provider: Dr. Elena Rivera, Riverside Primary Care. Hypertension managed with amlodipine."),
        fixture("raj", "rec_r_cardiology", "ehr", "Hudson Heart Center", "clinical_encounter", at(start, -26, 14),
                "Cardiology visit. Blood pressure 148/92. Amlodipine dose increased by the cardiologist."),
        fixture("raj", "wear_r_steps", "wearable", "Apple Watch", "wearable_observation", steps,
                f"Step count 3,400 on {day_label(steps)}.", device_id="apple-watch-raj", observation_type="step_count", value=3400, unit="steps"),
    ]
    if variant != "no_care_plan":
        events.append(fixture("sarah", "rec_a_discharge", "ehr", "Hospital B / Emergency", "care_plan",
                      at(start, -5, 14), "Treated for asthma exacerbation. Arrange follow-up within 7 calendar days. Contact the care team if nighttime symptoms return.",
                      care_plan_items=[dict(external_item_id="followup-1", action_type="arrange_followup",
                      instruction="Arrange follow-up within 7 calendar days.", due_date=at(start, 2, 0)[:10],
                      trigger_conditions=["nighttime symptoms return"])]))
    for event in (e for e in events if e.profile_id in members):
        insert_event(db, event, event.external_id)
    for pid, sid, text in [("sarah", "msg_a_run", "I've started running outside most mornings lately."),
                           ("daniel", "msg_b_read", "I read a book every evening before bed."),
                           ("emma", "msg_c_soccer", "I play soccer after school on Tuesdays."),
                           ("ruth", "msg_d_walk", "I walk around the block after lunch most days."),
                           ("raj", "msg_r_walk", "I take a short walk with Leo after dinner most evenings."),
                           ("maya", "msg_m_yoga", "I do yoga on Saturday mornings."),
                           ("leo", "msg_l_chess", "I go to chess club on Thursdays.")]:
        if pid not in members:
            continue
        ev = fixture(pid, sid, "patient", "Patient conversation", "patient_observation", at(start, -2, 18), text)
        source, _ = insert_event(db, ev, sid)
        mid = add_memory(db, pid, source, "semantic", "routine", "regular_activity", text, {"extraction": "seeded"}, mid="mem_"+sid)
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                   (sid, pid, "user", text, source["occurred_at"], sid, sid, "seeded", encode({"extracted_memory_ids":[mid]})))
    if variant == "followup_confirmed" and only is None:
        plan = one(db, "SELECT id FROM plans WHERE profile_id='sarah'")
        ev = fixture("sarah", "provider_a_existing", "mock_provider", "Simulated scheduling desk", "provider_confirmation",
                     START, f"Appointment confirmed for {day_label(at(start, 2, 10))} at 10:30 Eastern.", plan_item_id=plan["id"],
                     appointment_at=at(start, 2, 10, 30))
        record, _ = insert_event(db, ev, ev.external_id)
        db.execute("UPDATE plans SET resolution_event_id=? WHERE profile_id=? AND id=?", (record["id"], "sarah", plan["id"]))
    db.execute(f"UPDATE profiles SET dirty=0 WHERE id IN ({','.join('?' * len(members))})", tuple(members))


# A synthetic upstream clinical feed. Records become available at their timestamp and are pulled by `sync`,
# from both the scheduled worker and the presenter control, through the same idempotent ingestion path.
def upstream(start):
    return [
        fixture("raj", "upstream_r_bmp", "ehr", "Hudson Heart Center", "clinical_fact", at(start, 1, 7),
                "Basic metabolic panel within reference range."),
        fixture("raj", "upstream_r_followup", "ehr", "Hudson Heart Center", "care_plan", at(start, 1, 7, 30),
                "Cardiology follow-up note. Blood pressure remains above goal after the amlodipine increase. "
                "Arrange a primary care follow-up within 14 days for a blood pressure recheck.",
                care_plan_items=[dict(external_item_id="pcp-recheck-1", action_type="arrange_followup",
                                      instruction="Arrange a primary care follow-up within 14 days for a blood pressure recheck.",
                                      due_date=at(start, 15, 0)[:10], trigger_conditions=[])]),
    ]


def upstream_due(start, current):
    """Synthetic upstream records whose timestamp is at or before the current clock."""
    return [e for e in upstream(start) if utc(e.occurred_at) <= current]
