import logging
from contextlib import ExitStack, contextmanager
from datetime import datetime, time, timedelta
import re
from threading import RLock
from time import monotonic
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import ValidationError

from .access import ACT, MEMBERS, mentioned_members, permissions, relationship
from .context import is_negated, retrieve
from .domain import ChatOutput, ReviewOutput
from .coordination import coordinate, label, prepare_request, seed_directory
from .fixtures import fixture, morning_environment, seed, upstream_due
from .model import MockModel, ModelFailure, correction
from .store import (MORNING, PROFILES, add_memory, calendar_offset, connect, encode, initialize, insert_event, now,
                    one, plan_id, profile, scoped, shift, uid, utc, utcnow)
from .voice_transport import call_request, decide, evidence as voice_evidence
from .workflow import CAREGIVER_SOURCE, VOICE_SOURCE, EvidenceError, act, apply_confirmation, propose, task_detail, validate_candidate

URGENT = re.compile(r"\b(can(?:not|'t|’t) breathe|struggling to breathe|gasping for (?:air|breath)|"
                    r"severe (?:difficulty breathing|trouble breathing|shortness of breath|chest pain)|can barely breathe)\b", re.I)
REFUSAL = ("I can't share or look up health information about {names}. They haven't given you access to "
           "their records, and I haven't opened them.")
REDIRECT = "You have access to {names}. Select their profile to ask about them, so answers stay tied to the right record."
SAFETY_REPLY = "If you are having severe trouble breathing or another medical emergency now, call 911 or your local emergency number immediately."


class Service:
    def __init__(self, path, model, demo=True, voice=None, calendar="fixed", prepare=()):
        self.path, self.model, self.demo, self.voice, self.calendar = path, model, demo, voice, calendar
        self.prepared = tuple(prepare)
        self.locks = {pid: RLock() for pid in PROFILES}
        initialize(path)
        with connect(path) as db:
            state = one(db, "SELECT * FROM settings")
            if not state:
                seed(db, demo=demo, calendar=calendar)
            elif (state["mode"] == "demo") != demo:
                raise RuntimeError("Demo and wall-clock modes require separate databases")
            else:
                existing = {r["id"] for r in db.execute("SELECT id FROM profiles")}
                if demo and existing - set(PROFILES):
                    # A demo store from an earlier fictional cast: its records share ids with the current one, so start over.
                    seed(db, state["variant"], demo, calendar=calendar)
                elif missing := [pid for pid in PROFILES if pid not in existing]:
                    seed(db, state["variant"], demo, only=missing)  # A store created before these members existed.
                if not one(db, "SELECT id FROM providers"):
                    seed_directory(db)
            db.execute("UPDATE runs SET status='failed',summary='process_interrupted',finished_at=? WHERE status='running'", (utcnow(),))

    def lock(self, pid):
        if pid not in self.locks:
            raise HTTPException(404, "Unknown profile")
        return self.locks[pid]

    @contextmanager
    def household(self):
        with ExitStack() as stack:
            for lock in self.locks.values():
                stack.enter_context(lock)
            yield

    def reset(self, variant):
        with self.household(), connect(self.path) as db:
            if not self.demo or db.execute("PRAGMA application_id").fetchone()[0] != 1129270868:
                raise HTTPException(409, "Reset requires an owned synthetic demo database")
            seed(db, variant, calendar=self.calendar)
        if variant == "main":
            for pid in self.prepared:
                self.prepare(pid, live=False)
        with connect(self.path) as db:
            return {"status": "reset", "profile_ids": list(PROFILES), "clock": now(db), "variant": variant}

    def ingest(self, event):
        pid = event.profile_id
        if event.source_name == VOICE_SOURCE or event.source_name.startswith(CAREGIVER_SOURCE):
            raise HTTPException(422, "Phone confirmations and caregiver conversations are recorded only by STAR itself")
        with self.lock(pid), connect(self.path) as db:
            source, created = insert_event(db, event)
            if created:
                if event.event_type == "provider_confirmation":
                    apply_confirmation(db, source)
                elif event.event_type == "memory_correction":
                    prev = scoped(db, "memory", pid, event.payload.correction_of)
                    add_memory(db, pid, source, prev["kind"], prev["category"], prev["canonical_key"],
                               event.payload.text, {}, prev["id"])
                elif event.event_type == "patient_observation":
                    add_memory(db, pid, source, "episodic", "observation", source["id"], event.payload.text, {})
            return {"event_id": source["id"], "created": created, "plan_items": {
                    item.external_item_id: plan_id(pid, event.source_name, event.external_id, item.external_item_id)
                    for item in event.payload.care_plan_items}, "review_status":
                    ("next_scheduled_review" if self.demo else "queued") if created else "replayed"}

    def chat(self, pid, body, actor=None):
        """The caller has already authorized actor for pid. Requests about anyone else stop before retrieval."""
        actor = actor or pid
        with self.lock(pid):
            with connect(self.path) as db:
                person = profile(db, pid)
                msg = one(db, "SELECT * FROM messages WHERE profile_id=? AND client_id=? AND role='user'", (pid, body.client_message_id))
                if msg:
                    if msg["content"] != body.message:
                        raise HTTPException(409, "Conflicting message replay")
                    if msg["result"]:
                        return msg["result"]
                    source = scoped(db, "sources", pid, msg["source_id"])
                else:
                    others = sorted(mentioned_members(actor, body.message) - {pid})
                    if others and not URGENT.search(body.message):
                        return self.decline(db, pid, actor, body, others)
                    name = "Patient conversation" if actor == pid else f"Caregiver conversation ({MEMBERS[actor]['display_name']})"
                    event = fixture(pid, uid("chat"), "patient", name, "patient_observation", now(db), body.message)
                    source, _ = insert_event(db, event)
                    # Only a successfully extracted fact should wake the review worker for a chat turn.
                    db.execute("UPDATE profiles SET dirty=? WHERE id=?", (person["dirty"], pid))
                    db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,NULL)", (source["id"], pid, "user",
                               body.message, now(db), source["id"], body.client_message_id, "pending"))
                context = retrieve(db, pid, actor=actor, message=body.message)
            try:
                with connect(self.path) as db:
                    mids, evidence, found = [], [], None
                    if URGENT.search(body.message):
                        reply, status = SAFETY_REPLY, "safety_routed"
                    else:
                        output = ChatOutput.model_validate(self.model.chat(body.message, context))
                        evidence = output.reply_evidence_ids
                        if any(sid not in context["sources"] for sid in evidence):
                            raise EvidenceError("reply_evidence_outside_context")
                        if any(q.source_id not in evidence or q.excerpt not in context["sources"][q.source_id]["text"]
                               for q in output.quotations):
                            raise EvidenceError("unsupported_answer_excerpt")
                        if output.reply == "care_status":
                            plan_ids = {task["plan_item_id"] for task in context["tasks"]}
                            evidence = [p["source_id"] for p in context["plans"] if p["id"] in plan_ids]
                            evidence.extend(t["resolution_event_id"] for t in context["tasks"] if t["resolution_event_id"])
                        active_patient_keys = {f["canonical_key"] for f in context["facts"] if f["source_type"] == "patient"}
                        seen = set()
                        # A caregiver's first-person words never become the patient's symptoms; their preferences
                        # and observations about the patient are kept, attributed by the caregiver conversation source.
                        for fact in (f for f in output.facts if actor == pid or f.category in {"preference", "observation"}):
                            if fact.source_excerpt not in body.message or any(
                                part and part.lower() not in fact.source_excerpt.lower()
                                for part in (fact.frequency, fact.time_window)
                            ) or fact.canonical_key in seen:
                                raise EvidenceError("unsupported_extraction")
                            seen.add(fact.canonical_key)
                            if fact.correction_of and (not correction(body.message) or not any(
                                f["id"] == fact.correction_of and f["canonical_key"] == fact.canonical_key
                                and f["kind"] == fact.kind and f["category"] == fact.category for f in context["facts"]
                            )):
                                raise EvidenceError("invalid_correction")
                            if not fact.correction_of and correction(body.message) and (
                                fact.canonical_key in active_patient_keys or is_negated(fact.source_excerpt)
                            ):
                                raise EvidenceError("unmatched_correction")
                            value = {"frequency": fact.frequency, "time_window": fact.time_window}
                            if actor != pid:
                                value["reported_by"] = actor
                            mids.append(add_memory(db, pid, source, fact.kind, fact.category, fact.canonical_key,
                                                   fact.source_excerpt, value, fact.correction_of))
                        reply = self.render_reply(output, context, mids)
                        status = "processed"
                        if output.reply == "coordinate":
                            proposed = [t for t in context["tasks"] if t["state"] == "PROPOSED" and t["evidence_current"]
                                        and (not output.task_id or t["id"] == output.task_id)]
                            if len(proposed) == 1:
                                task = proposed[0]
                                found = coordinate(db, pid, task["id"], actor)
                                reply, status = self.render_options(found), "coordinated"
                                limits = found.get("constraints")
                                if (output.prepare_followup and limits and ACT in permissions(actor, pid)
                                        and limits["earliest_date"] <= limits["latest_date"]
                                        and found["status"] != "provider_unavailable"):
                                    if task["request_status"] != "prepared":
                                        prepare_request(db, pid, task["id"], actor, None)
                                    found["prepared"] = True
                                    reply = (f"I’ve prepared the follow-up request for {found['provider']['name']}. "
                                             "Review the scheduling details and approve the call when you’re ready.")
                            elif proposed:
                                reply = "Which follow-up would you like help arranging?"
                            else:
                                reply = "I couldn’t find a current follow-up to arrange in this care plan."
                    if mids:
                        db.execute("UPDATE profiles SET dirty=1 WHERE id=?", (pid,))
                    result = {"message_id": source["id"], "reply": reply, "evidence_ids": evidence,
                              "extracted_memory_ids": mids, "extraction_status": status, "acting_user": actor,
                              "model_mode": self.model.mode if status != "safety_routed" else None,
                              **({"coordination": found} if found else {})}
                    db.execute("UPDATE messages SET result=?,processing_status=? WHERE profile_id=? AND id=?",
                               (encode(result), status, pid, source["id"]))
                    db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)", (uid("reply"), pid, "assistant", reply,
                               now(db), source["id"], body.client_message_id, status, encode(result)))
                    return result
            except (ModelFailure, EvidenceError, HTTPException, ValidationError) as exc:
                with connect(self.path) as db:
                    db.execute("UPDATE messages SET processing_status='failed' WHERE profile_id=? AND id=?", (pid, source["id"]))
                raise HTTPException(503, "Model processing failed. Your message is saved. Retry with the same client_message_id.") from exc

    @staticmethod
    def decline(db, pid, actor, body, others):
        """Answer without retrieving any patient context or calling the model. Nothing is saved as memory."""
        denied = [o for o in others if relationship(actor, o) is None]
        names = " and ".join(MEMBERS[o]["display_name"] for o in (denied or others))
        reply, status = (REFUSAL, "access_refused") if denied else (REDIRECT, "profile_redirect")
        result = {"message_id": uid("msg"), "reply": reply.format(names=names), "evidence_ids": [],
                  "extracted_memory_ids": [], "extraction_status": status, "acting_user": actor}
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,NULL,?,?,?)", (result["message_id"], pid, "user", body.message,
                   now(db), body.client_message_id, status, encode(result)))
        db.execute("INSERT INTO messages VALUES (?,?,?,?,?,NULL,?,?,?)", (uid("reply"), pid, "assistant", result["reply"],
                   now(db), body.client_message_id, status, encode(result)))
        return result

    @staticmethod
    def render_options(found):
        p, cov, el, net = found["provider"], found["coverage"], found["eligibility"], found.get("network", {})
        if p["status"] != "found":
            return "I could not find a primary care provider in the available records."
        lines = [f'{p["name"]} at {p["practice"]} is the primary care provider on record.']
        lines.append(f'Insurance on file: {cov["plan_name"]} (member {cov["member_ref_masked"]}). Simulated eligibility: '
                     f'{el["status"]}. Simulated network check: {net.get("status", "unknown").replace("_", " ")}.'
                     if cov["status"] == "on_file" else "No insurance information is on file, so coverage could not be checked.")
        if found["status"] == "provider_unavailable":
            return " ".join(lines + ["The simulated scheduling system is unavailable right now. Nothing was requested; try again shortly."])
        if not found["options"]:
            return " ".join(lines + ["No appointments are open before the due date. I can check again later."])
        if any(o["matches_preference"] for o in found["options"]):
            lines.append("Following the remembered preference: " + found["preferences"][0]["content"])
        lines.append("Options: " + "; ".join(o["label"] + (" (matches preference)" if o["matches_preference"] else "")
                                            for o in found["options"]) + ". Choose one to review the exact request before anything is sent.")
        return " ".join(lines)

    @staticmethod
    def render_reply(output, context, mids):
        if output.response_text and ((output.reply == "recall" and output.quotations) or
                (output.reply == "recorded" and mids) or output.reply in {"acknowledge", "unknown"}):
            return output.response_text
        if output.reply == "recall" and output.reply_evidence_ids:
            excerpts = [(q.source_id, q.excerpt) for q in output.quotations] or [
                (i, context["sources"][i]["text"]) for i in output.reply_evidence_ids]
            return "\n".join(f'{context["sources"][sid]["name"]} recorded: “{text}”' for sid, text in excerpts)
        if output.reply == "care_status" and context["tasks"]:
            return "\n".join(f'Follow-up arrangement due {t["due_date"]}: {t["state"].lower()}.'
                             for t in context["tasks"])
        if mids and output.facts and output.facts[0].category == "preference":
            return "Got it. I'll remember that preference and use it when arranging appointments."
        if mids:
            return "I saved your report in your patient memory. You can inspect its source below."
        if output.reply in {"unknown", "recall", "care_status"}:
            return "I could not find that information in your available records."
        return "I saved your message in this conversation."

    def prepare(self, pid, live=True):
        """Persist one validated follow-up proposal for a presentation profile. Reused once stored.

        One live review is tried when requested. If it is unavailable or fails validation, the deterministic
        reviewer runs through the same evidence validation, and the run records which reviewer produced it."""
        with connect(self.path) as db:
            if one(db, "SELECT id FROM tasks WHERE profile_id=? LIMIT 1", (pid,)):
                return {"status": "reused"}
        outcome = self.review(pid, "scheduled", "demo_preparation") if live and self.model.configured else None
        if not outcome or outcome["status"] != "accepted":
            outcome = self.review(pid, "scheduled", "demo_preparation_deterministic", MockModel())
        return outcome

    def review(self, pid, trigger="manual", initiator="console", model=None):
        model = model or self.model
        with self.lock(pid):
            started = monotonic()
            rid = uid("run")
            with connect(self.path) as db:
                context = retrieve(db, pid)
                db.execute("INSERT INTO runs VALUES (?,?,?,?,?,NULL,?,?,?,?,?,?,?,NULL)", (rid, pid, trigger,
                           initiator, utcnow(), context["as_of"], "running", model.mode,
                           encode(sorted(context["sources"])), "Retrieving and reviewing evidence", "[]", "[]"))
            ids, tids = [], []

            def finish(db, status, summary):
                db.execute("""UPDATE runs SET status=?,summary=?,finished_at=?,latency_ms=?,insight_ids=?,task_ids=?
                              WHERE profile_id=? AND id=?""", (status, summary, utcnow(), round((monotonic()-started)*1000),
                                                               encode(ids), encode(tids), pid, rid))
                return {"run_id": rid, "profile_id": pid, "status": status, "summary": summary, "insight_ids": ids, "task_ids": tids}

            try:
                output = ReviewOutput.model_validate(model.review(context))
                verified = [(candidate, *validate_candidate(candidate, context, getattr(model, "supports_followup", None)))
                            for candidate in output.candidates]
                with connect(self.path) as db:
                    for candidate, plan, evidence in verified:
                        changed = propose(db, pid, rid, candidate, plan, evidence)
                        if changed:
                            ids.append(changed[0])
                            tids.append(changed[1])
                    if ids:
                        return finish(db, "accepted", "Validated cited records and saved care action")
                    return finish(db, "no_op", "No new supported care action")
            except (ModelFailure, ValidationError, EvidenceError) as exc:
                # All candidate writes rolled back together, including earlier accepted candidates.
                ids.clear()
                tids.clear()
                with connect(self.path) as db:
                    if isinstance(exc, ModelFailure):
                        return finish(db, "failed", "model_unavailable_or_invalid")
                    return finish(db, "rejected", str(exc) if isinstance(exc, EvidenceError) else "invalid_proposal_schema")

    def sync(self, review=False):
        """Pull due records from the synthetic upstream feed. Replays are no-ops, so this is safe to repeat."""
        with connect(self.path) as db:
            clock, days = now(db), calendar_offset(db)
        created = [(e.profile_id, r["event_id"]) for e in upstream_due(clock, days) if (r := self.ingest(e))["created"]]
        runs = [self.review(pid, "event", "sync") for pid in dict.fromkeys(p for p, _ in created)] if review else []
        return {"clock": clock, "created": [{"profile_id": p, "event_id": i} for p, i in created], "runs": runs}

    def tick(self, initiator="worker"):
        if self.voice:
            try:
                self.voice.poll(self)
            except Exception as exc:  # A voice lookup problem must not stop reviews.
                logging.getLogger(__name__).error("Voice poll failed (%s)", type(exc).__name__)
        self.sync()
        results = []
        for pid in PROFILES:
            with self.lock(pid):
                with connect(self.path) as db:
                    person = profile(db, pid)
                    current = now(db)
                    due = current >= person["next_review"]
                    if not due:
                        if not person["dirty"]:
                            continue
                        if self.demo and not one(db, """SELECT 1 AS ready FROM memory m JOIN plans p
                                ON p.profile_id=m.profile_id WHERE m.profile_id=? AND m.category='observation'
                                AND m.source_type='patient' AND m.status='active' AND m.observed_at<=?
                                AND p.resolution_event_id IS NULL LIMIT 1""", (pid, current)):
                            continue
                result = self.review(pid, "scheduled" if due else "event", initiator)
                if result["status"] != "failed":
                    with connect(self.path) as db:
                        if due:
                            zone = ZoneInfo(person["timezone"])
                            tomorrow = datetime.fromisoformat(current).astimezone(zone).date() + timedelta(days=1)
                            next_at = utc(datetime.combine(tomorrow, time(8), zone))
                            db.execute("UPDATE profiles SET next_review=? WHERE id=?", (next_at, pid))
                        db.execute("UPDATE profiles SET dirty=0 WHERE id=?", (pid,))
                results.append(result)
        return results

    def advance(self):
        with self.household():
            with connect(self.path) as db:
                state = one(db, "SELECT * FROM settings")
                morning = shift(MORNING, calendar_offset(db))
                when = max(morning, state["clock"])
                db.execute("UPDATE settings SET clock=?", (when,))
                injected = morning_environment(db, morning) if state["variant"] != "no_pollen" else []
            return {"clock": when, "injected_event_ids": injected, "runs": self.tick("demo_clock")}

    def transition(self, pid, tid, action, client_id, expected_revision=None, actor=None, transport="simulated"):
        with self.lock(pid), connect(self.path) as db:
            return act(db, pid, tid, action, client_id, expected_revision, actor or pid, self.voice, transport)

    def voice_decision(self, pid, tid, actor, client_id, proposed_at=None):
        with self.household(), connect(self.path) as db:
            return decide(db, pid, tid, actor, client_id, proposed_at)

    def voice_evidence(self, pid, tid):
        with connect(self.path) as db:
            scoped(db, "tasks", pid, tid)
            return voice_evidence(db, pid, tid)

    def confirm(self, body):
        pid, tid = body.profile_id, body.task_id
        with self.household(), connect(self.path) as db:
            task = task_detail(db, pid, tid)
            if task["state"] == "RESOLVED" and any(a["client_action_id"] == body.client_action_id and
                    a["event_type"] == "CONFIRMED" for a in task["actions"]):
                return task
            if task["state"] != "REQUESTED":
                raise HTTPException(409, "Approve the simulated request before confirmation")
            zone = ZoneInfo(profile(db, pid)["timezone"])
            when = (datetime.fromisoformat(now(db)) + timedelta(minutes=1)).isoformat()
            db.execute("UPDATE settings SET clock=?", (when,))
            date = max(datetime.fromisoformat(task["due_date"]).date(), datetime.fromisoformat(when).astimezone(zone).date() + timedelta(days=1))
            appointment_dt = datetime.combine(date, time(10, 30), zone)
            appointment = appointment_dt.isoformat()
            display_time = f"{appointment_dt.strftime('%B')} {appointment_dt.day} at {appointment_dt.strftime('%I:%M %p %Z').lstrip('0')}"
            text = f"Simulated appointment confirmed for {display_time}."
            request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=? AND status='submitted'", (pid, tid))
            if request and not request["starts_at"]:
                # Constraints were approved: the simulated desk books its first opening inside them.
                limits = call_request(db, pid, request)
                slot = next((s for s in db.execute("SELECT id,starts_at FROM slots WHERE provider_id=? AND status='open' ORDER BY starts_at",
                                                   (request["provider_id"],))
                             if datetime.fromisoformat(s["starts_at"]) > datetime.fromisoformat(when)
                             and not limits.violations(datetime.fromisoformat(s["starts_at"]))), None)
                if not slot:
                    raise HTTPException(409, "The simulated desk has no opening inside the approved constraints.")
                db.execute("UPDATE requests SET slot_id=?,starts_at=?,shared=? WHERE task_id=?", (
                    slot["id"], slot["starts_at"], encode({**request["shared"], "appointment": label(slot["starts_at"])}), tid))
                request = one(db, "SELECT * FROM requests WHERE profile_id=? AND task_id=?", (pid, tid))
            if request:
                appointment = request["starts_at"]
                text = f'Simulated confirmation: {request["shared"]["provider"]} confirmed {request["shared"]["patient"]} for {label(appointment)}.'
            event = fixture(pid, body.client_action_id, "mock_provider", "Simulated scheduling desk", "provider_confirmation",
                            when, text, task_id=tid,
                            plan_item_id=task["plan_item_id"], appointment_at=appointment)
            source, _ = insert_event(db, event)
            apply_confirmation(db, source)
            return task_detail(db, pid, tid)
