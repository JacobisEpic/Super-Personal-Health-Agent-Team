from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .store import now, profile, rows


def retrieve(db, pid):
    person = profile(db, pid)
    when = now(db)
    today = datetime.fromisoformat(when).astimezone(ZoneInfo(person["timezone"])).date()
    cutoff = (datetime.fromisoformat(when) - timedelta(hours=48)).isoformat()
    plans = rows(db, """SELECT p.* FROM plans p JOIN sources s ON s.id=p.source_id AND s.profile_id=p.profile_id
                        WHERE p.profile_id=? AND s.occurred_at<=? ORDER BY due_date""", (pid, when))
    for plan in plans:
        plan["deadline_status"] = "overdue" if plan["due_date"] < today.isoformat() else "due"
    tasks = rows(db, "SELECT id,plan_item_id,state,due_date,resolution_event_id FROM tasks WHERE profile_id=?", (pid,))
    facts = rows(db, """SELECT * FROM memory WHERE profile_id=? AND status='active' AND observed_at<=?
                        ORDER BY observed_at DESC,rowid DESC LIMIT 40""", (pid, when))
    environmental = rows(db, """SELECT * FROM sources WHERE profile_id=? AND source_type='environment'
                                AND occurred_at BETWEEN ? AND ? ORDER BY occurred_at DESC LIMIT 6""", (pid, cutoff, when))
    source_ids = {f["source_id"] for f in facts} | {p["source_id"] for p in plans} | {
        p["resolution_event_id"] for p in plans if p["resolution_event_id"]}
    sources = {s["id"]: s for s in environmental}
    if source_ids:
        slots = ",".join("?" for _ in source_ids)
        for s in rows(db, f"SELECT * FROM sources WHERE profile_id=? AND id IN ({slots})", (pid, *source_ids)):
            sources[s["id"]] = s
    return {"profile_id": pid, "as_of": when, "plans": plans, "tasks": tasks, "facts": facts,
            "sources": {sid: {"type": s["source_type"], "event_type": s["event_type"], "name": s["source_name"],
                              "time": s["occurred_at"], "text": s["payload"]["text"]} for sid, s in sources.items()}}


def citation(context, sid, role):
    s = context["sources"][sid]
    return {"id": sid, "role": role, "source_name": s["name"], "excerpt": s["text"], "occurred_at": s["time"]}
