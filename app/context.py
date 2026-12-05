import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .access import MEMBERS, relationship
from .coordination import find_appointments, get_primary_care_provider, scheduling_constraints
from .signals import combined_signals
from .store import now, profile, rows



def retrieve(db, pid, *, actor=None, message=""):
    person = profile(db, pid)
    when = now(db)
    today = datetime.fromisoformat(when).astimezone(ZoneInfo(person["timezone"])).date().isoformat()
    cutoff = (datetime.fromisoformat(when) - timedelta(hours=48)).isoformat()
    plans = rows(db, """SELECT p.* FROM plans p JOIN sources s ON s.id=p.source_id AND s.profile_id=p.profile_id
                        WHERE p.profile_id=? AND s.occurred_at<=? ORDER BY due_date""", (pid, when))
    for plan in plans:
        if plan["due_date"] < today:
            plan["deadline_status"] = "overdue"
        else:
            plan["deadline_status"] = "due_today" if plan["due_date"] == today else "upcoming"
    tasks = rows(db, """SELECT t.id,t.plan_item_id,t.state,t.due_date,t.resolution_event_id,t.evidence,
                               r.starts_at AS appointment_time,r.status AS request_status
                        FROM tasks t LEFT JOIN requests r ON r.task_id=t.id AND r.profile_id=t.profile_id
                        WHERE t.profile_id=? ORDER BY t.updated_at DESC,t.rowid DESC""", (pid,))
    pinned = {e["memory_id"] for t in tasks if t["state"] == "PROPOSED"
              for e in t["evidence"] if e.get("memory_id")}
    topic = message or " ".join(c for p in plans if not p["resolution_event_id"] for c in p["trigger_conditions"])
    common = {"what", "that", "this", "with", "have", "about", "please", "does", "were"}
    terms = list(dict.fromkeys(w for w in re.findall(r"[a-z]{4,}", topic.lower()) if w not in common))[:40]
    ordering = " + ".join("(instr(lower(content), ?) > 0)" for _ in terms)
    ordering = f"{ordering} DESC," if ordering else ""
    facts = []
    for kind, limit in (("episodic", 24), ("semantic", 12), ("clinical", 16)):
        facts.extend(rows(db, f"""SELECT * FROM memory WHERE profile_id=? AND kind=? AND status='active'
                          AND observed_at<=? ORDER BY {ordering}observed_at DESC,rowid DESC LIMIT ?""",
                          (pid, kind, when, *terms, limit)))
    missing = pinned - {f["id"] for f in facts}
    if missing:
        slots = ",".join("?" for _ in missing)
        facts.extend(rows(db, f"""SELECT * FROM memory WHERE profile_id=? AND observed_at<=?
                                  AND status='active' AND id IN ({slots})""", (pid, when, *missing)))
    active_ids = {f["id"] for f in facts}
    for task in tasks:
        task["evidence_current"] = all(e["memory_id"] in active_ids for e in task["evidence"] if e.get("memory_id"))
        task["evidence_ids"] = list(dict.fromkeys(e["id"] for e in task.pop("evidence")
                                                  if not e.get("memory_id") or e["memory_id"] in active_ids))
    environmental = rows(db, """SELECT * FROM sources WHERE profile_id=? AND source_type='environment'
                                AND occurred_at BETWEEN ? AND ? ORDER BY occurred_at DESC LIMIT 6""", (pid, cutoff, when))
    source_ids = {f["source_id"] for f in facts} | {p["source_id"] for p in plans} | {
        p["resolution_event_id"] for p in plans if p["resolution_event_id"]}
    sources = {s["id"]: s for s in environmental}
    if source_ids:
        slots = ",".join("?" for _ in source_ids)
        for s in rows(db, f"SELECT * FROM sources WHERE profile_id=? AND id IN ({slots})", (pid, *source_ids)):
            sources[s["id"]] = s
    # A source can support multiple facts. Expose only active excerpts in ordinary model context.
    for sid, source in sources.items():
        if source["source_type"] == "patient":
            source["payload"]["text"] = "\n".join(dict.fromkeys(f["source_excerpt"] for f in facts if f["source_id"] == sid))
    # Redirections, pending messages, and turns citing corrected memories are excluded from history.
    history = rows(db, """SELECT role,content,created_at,processing_status,source_id,result FROM messages
              WHERE profile_id=? AND created_at<=? AND processing_status IN
              ('processed','seeded','coordinated','proactive','status') AND NOT EXISTS
              (SELECT 1 FROM memory m WHERE m.profile_id=messages.profile_id AND m.source_id=messages.source_id
               AND m.status!='active') ORDER BY created_at DESC,rowid DESC LIMIT 16""", (pid, when))
    conversation = []
    for turn in reversed(history):
        result = turn.pop("result") or {}
        task_id = result.get("task_id") or (result.get("coordination") or {}).get("task_id")
        if any(sid not in sources for sid in result.get("evidence_ids", [])):
            continue
        if task_id and not any(t["id"] == task_id and t["evidence_current"] for t in tasks):
            continue
        conversation.append({**turn, "author": result.get("acting_user") if turn["role"] == "user" else "STAR",
                             "task_id": task_id})
    availability = []
    if actor and any(t["state"] == "PROPOSED" for t in tasks):
        provider = get_primary_care_provider(db, pid)
        if provider.get("provider_id"):
            preferences = [f for f in facts if f["category"] == "preference"]
            for task in tasks:
                if task["state"] == "PROPOSED" and task["evidence_current"]:
                    options = find_appointments(db, pid, provider["provider_id"], task["due_date"], preferences)
                    constraints, calendar = scheduling_constraints(db, pid, task)
                    availability.append({"task_id": task["id"], "status": options["status"], "options": options["options"][:5],
                                         "constraints": constraints, "reported_conflicts": calendar["busy"]})
    return {"profile_id": pid, "patient": person["display_name"], "as_of": when, "plans": plans, "tasks": tasks, "facts": facts,
            "speaker": {"name": MEMBERS[actor]["display_name"], "relationship": relationship(actor, pid)} if actor else None,
            "conversation": conversation, "availability": availability, "alerts": combined_signals(db, pid),
            "sources": {sid: {"type": s["source_type"], "event_type": s["event_type"], "name": s["source_name"],
                              "time": s["occurred_at"], "text": s["payload"]["text"]} for sid, s in sources.items()}}


def citation(context, sid, role, fact=None):
    s = context["sources"][sid]
    return {"id": sid, "role": role, "source_name": s["name"], "excerpt": fact["source_excerpt"] if fact else s["text"],
            "occurred_at": s["time"], **({"memory_id": fact["id"]} if fact else {})}


def is_negated(text):
    # Count corrections such as "once, not twice" retain an affirmative observation.
    polarity_text = re.sub(r"\bnot (?:once|twice|three times|\d+ times)\b", "", text.lower())
    return bool(re.search(r"\b(no|not|never|without|denies|stopped|(?:was|were|have|did|do|is|are)n['’]t)\b", polarity_text))


def matches_trigger(conditions, report):
    """A conservative guard for the supported action: require a documented cue in the report."""
    def terms(text):
        text = re.sub(r"\b(woke (?:me )?up|waking (?:me )?up|at night|last night|overnight|"
                      r"during the night|in the middle of the night|awakened from sleep)\b", "nighttime", text.lower())
        return {w.removesuffix("s") for w in re.findall(r"[a-z]{3,}", text)} - {
            "symptom", "return", "recur", "again", "reported", "new", "the", "and", "patient", "with", "occur"}
    if is_negated(report):
        return False
    observed = terms(report)
    for condition in conditions:
        required = terms(condition)
        if required and required <= observed:
            return True
    return False
