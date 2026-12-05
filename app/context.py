import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .store import now, profile, rows


def retrieve(db, pid):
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
    tasks = rows(db, "SELECT id,plan_item_id,state,due_date,resolution_event_id FROM tasks WHERE profile_id=?", (pid,))
    facts = []
    for kind, limit in (("episodic", 24), ("semantic", 12), ("clinical", 16)):
        facts.extend(rows(db, """SELECT * FROM memory WHERE profile_id=? AND kind=? AND status='active'
                          AND observed_at<=? ORDER BY observed_at DESC,rowid DESC LIMIT ?""", (pid, kind, when, limit)))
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
    return {"profile_id": pid, "as_of": when, "plans": plans, "tasks": tasks, "facts": facts,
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
