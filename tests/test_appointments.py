"""Proactive follow-up, tool-based appointment coordination, consent and household permissions for the Sebasten story."""
from fastapi.testclient import TestClient
import pytest

from app.coordination import check_eligibility, check_network
from app.main import create_app
from app.model import MockModel
from app.store import connect, rows

EMILY, B = {"X-Acting-User": "emily"}, "/v1/profiles/grace"


class Spy(MockModel):
    def __init__(self):
        self.contexts = []

    def chat(self, message, context):
        self.contexts.append(context)
        return super().chat(message, context)


@pytest.fixture
def c(tmp_path):
    with TestClient(create_app(tmp_path / "sebasten.db", Spy(), demo=True)) as client:
        yield client


def say(c, text, key, actor=EMILY):
    res = c.post(B + "/chat", headers=actor, json={"message": text, "client_message_id": key})
    res.raise_for_status()
    return res.json()


def proposed(c):
    assert c.post("/v1/demo/sync", headers=EMILY).json()["created"] == []  # Nothing upstream is due yet.
    c.post("/v1/demo/advance", headers=EMILY, json={}).raise_for_status()
    task, = c.get(B + "/tasks", headers=EMILY).json()
    return task


def choose(c, tid, slot):
    res = c.post(f"{B}/tasks/{tid}/request", headers=EMILY, json={"slot_id": slot})
    res.raise_for_status()
    return res.json()["task"]


def approve(c, tid, revision, key="approve"):
    return c.post(f"{B}/tasks/{tid}/approve", headers=EMILY, json={"client_action_id": key, "expected_revision": revision})


def test_sync_is_idempotent_and_background_review_posts_one_proactive_message(c):
    task = proposed(c)
    assert task["state"] == "PROPOSED" and task["due_date"] == "2026-04-21"
    assert c.post("/v1/demo/sync", headers=EMILY).json()["created"] == []
    c.post(B + "/agent/review", headers=EMILY, json={}).raise_for_status()
    c.post("/v1/demo/advance", headers=EMILY, json={}).raise_for_status()
    messages = c.get(B + "/messages", headers=EMILY).json()
    proactive = [m for m in messages if m["processing_status"] == "proactive"]
    assert len(proactive) == 1 and proactive[0]["result"]["task_id"] == task["id"]
    text, cited = proactive[0]["content"], proactive[0]["result"]["evidence_ids"]
    # Grounded in Emily's stored observations and Dr. Rivera's plan, quoted with their dates; no clinical conclusion.
    assert "“Mom was more confused this afternoon than she usually is.” (April 4)" in text and "At Grace's visit on April 3, Riverside Primary Care recorded this plan" in text
    assert "caregiver-reported difficulties with memory or daily functioning increase" in text and "due by 2026-04-21" in text
    assert not any(w in text.lower() for w in ("progress", "worsen", "diagnos", "decline", "dementia"))
    assert cited == ["rec_r_visit", "hist_g_01", "hist_g_02", "hist_g_03", "hist_g_05", "hist_g_07"] or set(cited) == {
        "rec_r_visit", "hist_g_01", "hist_g_02", "hist_g_03", "hist_g_05", "hist_g_07"}
    assert "keeping track" not in text and "Thursdays" not in text  # Not a change the plan names; not a clinical report.


def test_negative_controls_without_matching_plan(c):
    proposed(c)
    for pid, actor in [("emily", "emily"), ("leo", "leo"), ("daniel", "daniel")]:
        assert c.get(f"/v1/profiles/{pid}/tasks", headers={"X-Acting-User": actor}).json() == []


def test_full_appointment_flow_with_remembered_preference(c):
    say(c, "Mom prefers morning appointments.", "pref")
    pref, = [m for m in c.get(B + "/memory?kind=semantic", headers=EMILY).json()
             if m["category"] == "preference" and not m["source_id"].startswith("hist_")]
    assert pref["canonical_key"] == "morning_appointments"
    task = proposed(c)
    reply = say(c, "Can you help me book her follow-up appointment?", "book")
    assert reply["extraction_status"] == "coordinated"
    found = reply["coordination"]
    assert found["provider"]["name"] == "Dr. Elena Rivera" and found["eligibility"]["status"] == "active"
    assert found["network"]["status"] == "in_network" and found["coverage"]["member_ref_masked"] == "•••• 8213"
    assert "SYN-GS-48213" not in str(reply)
    assert found["options"][0]["matches_preference"] and "AM" in found["options"][0]["label"]
    assert approve(c, task["id"], task["revision"], "early").status_code == 409  # Options shown, none chosen yet.
    chosen = choose(c, task["id"], found["options"][0]["slot_id"])
    assert "Friday, April 17 at 9:00 AM" in chosen["draft"] and chosen["revision"] != task["revision"]
    assert approve(c, task["id"], chosen["revision"]).json()["state"] == "REQUESTED"
    assert c.get(f"{B}/tasks/{task['id']}/request", headers=EMILY).json()["request"]["status"] == "submitted"
    done = c.post("/v1/demo/confirm", headers=EMILY, json={"client_action_id": "conf", "profile_id": "grace", "task_id": task["id"]})
    assert done.json()["state"] == "RESOLVED"
    memory = c.get(B + "/memory?kind=semantic", headers=EMILY).json()
    assert any(m["category"] == "appointment" and "April 17" in m["content"] for m in memory)
    summary = c.get(f"{B}/tasks/{task['id']}/visit-summary", headers=EMILY).json()
    assert summary["appointment"] == "Friday, April 17 at 9:00 AM"
    with connect(c.app.state.service.path) as db:
        owned = {r["id"] for r in rows(db, "SELECT id FROM sources WHERE profile_id='grace'")}
    assert {i["source_id"] for i in summary["items"]} <= owned
    tools = [t["tool"] for t in c.get(f"{B}/tasks/{task['id']}/request", headers=EMILY).json()["tool_calls"]]
    assert {"find_appointments", "check_network", "submit_appointment_request"} <= set(tools)


def test_changed_availability_and_stale_revision_require_new_review(c):
    task = proposed(c)
    assert approve(c, task["id"], task["revision"], "unchosen").status_code == 409
    first = choose(c, task["id"], "slot_rv_2")
    c.post("/v1/demo/slots/slot_rv_2/unavailable", headers=EMILY).raise_for_status()
    assert approve(c, task["id"], first["revision"]).status_code == 409
    second = choose(c, task["id"], "slot_rv_3")
    assert approve(c, task["id"], first["revision"], "old").status_code == 409
    assert approve(c, task["id"], second["revision"]).json()["state"] == "REQUESTED"
    assert approve(c, task["id"], second["revision"]).json()["state"] == "REQUESTED"  # Same client action replays.
    assert approve(c, task["id"], second["revision"], "again").status_code == 409  # No duplicate submission.
    assert c.post(f"{B}/tasks/{task['id']}/request", headers=EMILY, json={"slot_id": "slot_rv_4"}).status_code == 409


def test_provider_failure_recovers_and_no_availability_is_reported(c):
    task = proposed(c)
    chosen = choose(c, task["id"], "slot_rv_1")
    c.post("/v1/demo/providers/prov_rivera/status", headers=EMILY, json={"status": "offline"}).raise_for_status()
    assert approve(c, task["id"], chosen["revision"]).status_code == 503
    assert c.get(B + "/tasks", headers=EMILY).json()[0]["state"] == "PROPOSED"
    assert c.post(f"{B}/tasks/{task['id']}/coordinate", headers=EMILY).json()["status"] == "provider_unavailable"
    c.post("/v1/demo/providers/prov_rivera/status", headers=EMILY, json={"status": "online"}).raise_for_status()
    for slot in ("slot_rv_2", "slot_rv_3", "slot_rv_4"):
        c.post(f"/v1/demo/slots/{slot}/unavailable", headers=EMILY).raise_for_status()
    assert [o["slot_id"] for o in c.post(f"{B}/tasks/{task['id']}/coordinate", headers=EMILY).json()["options"]] == ["slot_rv_1"]
    c.post("/v1/demo/slots/slot_rv_1/unavailable", headers=EMILY).raise_for_status()
    found = c.post(f"{B}/tasks/{task['id']}/coordinate", headers=EMILY).json()
    assert found["status"] == "none_available" and found["options"] == []


def test_missing_insurance_is_distinct_from_eligibility_and_network(c):
    with connect(c.app.state.service.path) as db:
        assert check_eligibility(db, "daniel", "2026-04-14")["status"] == "unknown"
        assert check_network(db, "daniel", "prov_rivera")["status"] == "unknown"
        assert check_network(db, "sarah", "prov_rivera")["status"] == "in_network"


@pytest.mark.parametrize("actor,status", [("leo", 403), ("sarah", 403), ("daniel", 403), ("nobody", 401), (None, 401)])
def test_unauthorized_tool_calls_and_actions(c, actor, status):
    task = proposed(c)
    headers = {"X-Acting-User": actor} if actor else {}
    calls = [c.post(f"{B}/tasks/{task['id']}/coordinate", headers=headers),
             c.post(f"{B}/tasks/{task['id']}/request", headers=headers, json={"slot_id": "slot_rv_1"}),
             c.post(f"{B}/tasks/{task['id']}/approve", headers=headers, json={"client_action_id": "x"}),
             c.get(f"{B}/tasks/{task['id']}/visit-summary", headers=headers),
             c.post(B + "/chat", headers=headers, json={"message": "Book it", "client_message_id": "x"})]
    assert [r.status_code for r in calls] == [status] * 5
    assert "Rivera" not in str([r.json() for r in calls])


def test_view_permission_does_not_allow_acting(c):
    assert c.get("/v1/profiles/ruth/sources", headers={"X-Acting-User": "sarah"}).is_success
    denied = c.post("/v1/profiles/ruth/tasks/any/approve", headers={"X-Acting-User": "sarah"}, json={"client_action_id": "x"})
    assert denied.status_code == 403 and "not authorized to act" in denied.json()["detail"]


def test_caregiver_symptom_is_not_patient_memory_and_child_cannot_ask_about_grandma(c):
    say(c, "I have a headache today.", "mine")
    assert not [m for m in c.get(B + "/memory?kind=episodic", headers=EMILY).json() if m["category"] == "symptom"]
    leo = c.post("/v1/profiles/leo/chat", headers={"X-Acting-User": "leo"},
                 json={"message": "What medicine does Grandma take?", "client_message_id": "g"}).json()
    assert leo["extraction_status"] == "access_refused" and "alzheimer" not in str(leo).lower()
    assert all(ctx["profile_id"] != "grace" for ctx in c.app.state.service.model.contexts[1:])


def test_missing_identity_fails_closed_everywhere(c):
    for path in ["/v1/profiles", "/v1/household", B + "/sources", B + "/messages", B + "/tasks"]:
        assert c.get(path).status_code == 401
    assert c.post("/v1/demo/advance", json={}).status_code == 401
    assert c.post("/v1/demo/slots/slot_rv_1/unavailable").status_code == 401
    assert c.post("/v1/demo/reset", json={}).status_code == 401
    assert c.post("/v1/demo/providers/prov_rivera/status", json={"status": "offline"}).status_code == 401
