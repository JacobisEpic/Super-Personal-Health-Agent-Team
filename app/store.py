import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import HTTPException

from .access import MEMBERS

START = "2026-04-13T21:00:00+00:00"
MORNING = "2026-04-14T12:00:00+00:00"
PROFILES = tuple(MEMBERS)
ZONE = ZoneInfo("America/New_York")
JSON_FIELDS = {"payload", "structured_value", "trigger_conditions", "evidence", "result",
               "retrieved_source_ids", "insight_ids", "task_ids", "reply_evidence_ids", "arguments", "shared",
               "call_request", "reasons", "outcome"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (singleton INTEGER PRIMARY KEY CHECK(singleton=1), clock TEXT, variant TEXT, mode TEXT);
CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, household_id TEXT, display_name TEXT, timezone TEXT, demo_region TEXT, next_review TEXT, dirty INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sources (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), source_type TEXT, source_name TEXT,
 external_id TEXT, event_type TEXT, occurred_at TEXT, ingested_at TEXT, payload TEXT,
 UNIQUE(profile_id, source_name, external_id));
CREATE TABLE IF NOT EXISTS memory (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), kind TEXT, category TEXT, canonical_key TEXT,
 content TEXT, structured_value TEXT, source_type TEXT, source_id TEXT REFERENCES sources(id), observed_at TEXT,
 recorded_at TEXT, status TEXT, supersedes_id TEXT REFERENCES memory(id), source_excerpt TEXT);
CREATE TABLE IF NOT EXISTS plans (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), source_id TEXT REFERENCES sources(id),
 instruction TEXT, action_type TEXT, due_date TEXT, trigger_conditions TEXT, resolution_event_id TEXT REFERENCES sources(id));
CREATE TABLE IF NOT EXISTS messages (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), role TEXT, content TEXT, created_at TEXT,
 source_id TEXT REFERENCES sources(id), client_id TEXT, processing_status TEXT, result TEXT, UNIQUE(profile_id,client_id,role));
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), trigger_type TEXT, initiator TEXT, started_at TEXT,
 finished_at TEXT, context_time TEXT, status TEXT, model_mode TEXT, retrieved_source_ids TEXT, summary TEXT,
 insight_ids TEXT, task_ids TEXT, latency_ms INTEGER);
CREATE TABLE IF NOT EXISTS insights (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), plan_item_id TEXT REFERENCES plans(id), title TEXT,
 summary TEXT, uncertainty TEXT, proposed_action TEXT, evidence TEXT, created_at TEXT, originating_run_id TEXT REFERENCES runs(id),
 UNIQUE(profile_id,plan_item_id));
CREATE TABLE IF NOT EXISTS tasks (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), plan_item_id TEXT REFERENCES plans(id), action_type TEXT,
 title TEXT, due_date TEXT, state TEXT, evidence TEXT, draft TEXT, originating_run_id TEXT REFERENCES runs(id),
 created_at TEXT, updated_at TEXT, request_id TEXT, resolution_event_id TEXT REFERENCES sources(id),
 UNIQUE(profile_id,plan_item_id,action_type));
CREATE TABLE IF NOT EXISTS providers (id TEXT PRIMARY KEY, status TEXT);
CREATE TABLE IF NOT EXISTS slots (id TEXT PRIMARY KEY, provider_id TEXT REFERENCES providers(id), starts_at TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS tool_calls (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), task_id TEXT, actor TEXT, tool TEXT,
 arguments TEXT, result TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS requests (
 task_id TEXT PRIMARY KEY REFERENCES tasks(id), profile_id TEXT NOT NULL REFERENCES profiles(id), provider_id TEXT,
 slot_id TEXT REFERENCES slots(id), starts_at TEXT, shared TEXT, status TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS voice_calls (
 task_id TEXT PRIMARY KEY REFERENCES tasks(id), profile_id TEXT NOT NULL REFERENCES profiles(id), state TEXT,
 conversation_id TEXT, call_sid TEXT, call_request TEXT, approved_at TEXT, proposed_at TEXT, reasons TEXT, outcome TEXT,
 started_at TEXT, updated_at TEXT, phase TEXT);
CREATE TABLE IF NOT EXISTS calendar (singleton INTEGER PRIMARY KEY CHECK(singleton=1), offset_days INTEGER);
CREATE TABLE IF NOT EXISTS actions (
 id TEXT PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profiles(id), task_id TEXT REFERENCES tasks(id),
 event_type TEXT, actor TEXT, occurred_at TEXT, client_action_id TEXT, payload TEXT,
 UNIQUE(profile_id,task_id,event_type));
"""


def uid(prefix):
    return f"{prefix}_{uuid4().hex}"


def plan_id(pid, source_name, external_id, item_id):
    return "plan_" + uuid5(NAMESPACE_URL, encode([pid, source_name, external_id, item_id])).hex


def utcnow():
    return datetime.now(UTC).isoformat()


def utc(value):
    return value.astimezone(UTC).isoformat()


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def unpack(row):
    return {k: json.loads(v) if k in JSON_FIELDS and v is not None else v for k, v in dict(row).items()}


def rows(db, sql, args=()):
    return [unpack(row) for row in db.execute(sql, args)]


def one(db, sql, args=()):
    row = db.execute(sql, args).fetchone()
    return unpack(row) if row else None


def require(row):
    if row is None:
        raise HTTPException(404, "Resource unavailable for this profile")
    return row


def profile(db, pid):
    if pid not in PROFILES:
        raise HTTPException(404, "Unknown demo profile")
    return require(one(db, "SELECT * FROM profiles WHERE id=?", (pid,)))


def scoped(db, table, pid, rid):
    return require(one(db, f"SELECT * FROM {table} WHERE profile_id=? AND id=?", (pid, rid)))


def calendar_offset(db):
    """Days the fictional timeline is moved so its dates fall on the real calendar (0 keeps the fixed April 2026 demo)."""
    row = one(db, "SELECT offset_days FROM calendar")
    return row["offset_days"] if row else 0


def real_offset(today=None):
    """Whole weeks (weekdays are kept) that put the demo's review morning on or after today."""
    today = today or datetime.now(ZONE).date()
    return max(0, -(-(today - datetime.fromisoformat(MORNING).astimezone(ZONE).date()).days // 7) * 7)


def shift(value, days):
    """Move an ISO date or datetime by whole days, keeping the New York wall-clock time and the original UTC/local style."""
    if not days or value is None:
        return value
    if len(value) == 10:
        return (date.fromisoformat(value) + timedelta(days=days)).isoformat()
    original = datetime.fromisoformat(value)
    moved = (original.astimezone(ZONE).replace(tzinfo=None) + timedelta(days=days)).replace(tzinfo=ZONE)
    return utc(moved) if original.utcoffset() == timedelta(0) else moved.isoformat()


def now(db):
    state = one(db, "SELECT * FROM settings")
    return state["clock"] if state["mode"] == "demo" else utcnow()


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        marker = db.execute("PRAGMA application_id").fetchone()[0]
        if marker != 1129270868 and (marker or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()):
            raise RuntimeError("Refusing to use a database not owned by Continuum")
        db.execute("PRAGMA application_id=1129270868")
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        if "phase" not in {r[1] for r in db.execute("PRAGMA table_info(voice_calls)")}:
            db.execute("ALTER TABLE voice_calls ADD COLUMN phase TEXT")


def add_memory(db, pid, source, kind, category, key, excerpt, value, supersedes=None, mid=None):
    mid = mid or uid("mem")
    if supersedes:
        previous = scoped(db, "memory", pid, supersedes)
        if not previous["observed_at"] <= source["occurred_at"] <= now(db):
            raise HTTPException(422, "Correction must follow the original report and be visible at the current clock")
        if previous["source_type"] != "patient" or previous["status"] != "active" or previous["canonical_key"] != key:
            raise HTTPException(422, "Correction requires a matching active patient-reported memory")
        db.execute("UPDATE memory SET status='superseded' WHERE profile_id=? AND id=?", (pid, supersedes))
    db.execute("INSERT INTO memory VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (mid, pid, kind, category, key, excerpt, encode(value), source["source_type"], source["id"],
                source["occurred_at"], utcnow(), "active", supersedes, excerpt))
    return mid


def insert_event(db, event, stable_id=None):
    pid = event.profile_id
    profile(db, pid)
    payload = event.payload.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    when = utc(event.occurred_at)
    previous = one(db, "SELECT * FROM sources WHERE profile_id=? AND source_name=? AND external_id=?",
                   (pid, event.source_name, event.external_id))
    if previous:
        if (previous["payload"], previous["event_type"], previous["occurred_at"], previous["source_type"]) != (
                payload, event.event_type, when, event.source_type):
            raise HTTPException(409, "Conflicting replay of immutable source")
        return previous, False
    sid = stable_id or uid("rec")
    db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?)", (sid, pid, event.source_type, event.source_name,
               event.external_id, event.event_type, when, utcnow(), encode(payload)))
    source = scoped(db, "sources", pid, sid)
    for item in event.payload.care_plan_items:
        db.execute("INSERT INTO plans VALUES (?,?,?,?,?,?,?,NULL)", (plan_id(pid, event.source_name, event.external_id, item.external_item_id), pid, sid, item.instruction,
                   item.action_type, item.due_date.isoformat(), encode(item.trigger_conditions)))
    if event.source_type == "ehr":
        add_memory(db, pid, source, "clinical", event.event_type, sid, payload["text"], {}, mid=f"mem_{sid}" if stable_id else None)
    elif event.source_type == "wearable":
        value = {k: payload.get(k) for k in ("device_id", "observation_type", "value", "unit")}
        add_memory(db, pid, source, "episodic", "wearable", payload["observation_type"], payload["text"], value,
                   mid=f"mem_{sid}" if stable_id else None)
    elif event.source_type == "care_team":
        # A paid caregiver's end-of-visit note, kept in the caregiver's words and never promoted to a symptom.
        add_memory(db, pid, source, "episodic", "visit_report", sid, payload["text"], {},
                   mid=f"mem_{sid}" if stable_id else None)
    db.execute("UPDATE profiles SET dirty=1 WHERE id=?", (pid,))
    return source, True
