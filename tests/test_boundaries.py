"""Regression cases for consent, corrected evidence and simulated time."""
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.model import MockModel
from app.store import connect, insert_event, one
from app.fixtures import fixture


@pytest.fixture
def c(tmp_path):
    with TestClient(create_app(tmp_path / "isolated.db", MockModel(), demo=True)) as client:
        yield client


BASE = "/v1/profiles/sarah"
REPORT = "I was coughing at night twice this week."


def message(c, text, key):
    return c.post(BASE+"/chat", json={"message":text,"client_message_id":key})


def test_correction_invalidates_draft_then_review_updates_same_task(c):
    message(c, REPORT, "report").raise_for_status()
    first = c.post(BASE+"/agent/review").json()
    tid, = first["task_ids"]
    message(c, "Actually, I coughed at night once, not twice.", "correction").raise_for_status()
    task, = c.get(BASE+"/tasks").json()
    assert task["evidence_current"] is False
    assert c.post(f"{BASE}/tasks/{tid}/approve",json={"client_action_id":"old"}).status_code == 409
    second = c.post(BASE+"/agent/review").json()
    assert second["task_ids"] == first["task_ids"]
    assert second["insight_ids"] == first["insight_ids"]
    task, = c.get(BASE+"/tasks").json()
    assert task["evidence_current"] and "Actually" in task["draft"]


def test_negated_symptoms_do_not_create_action(c):
    message(c, "I am not coughing at night.", "negative").raise_for_status()
    assert not c.get(BASE+"/memory?kind=episodic").json()
    assert c.post(BASE+"/agent/review").json()["status"] == "no_op"


def test_future_confirmation_cannot_close_current_obligation(c):
    message(c, REPORT, "report").raise_for_status()
    c.post(BASE+"/agent/review").raise_for_status()
    task, = c.get(BASE+"/tasks").json()
    c.post(f"{BASE}/tasks/{task['id']}/approve",json={"client_action_id":"approve"}).raise_for_status()
    event = fixture("sarah", "future-confirmation", "mock_provider", "Simulated desk", "provider_confirmation",
                    "2030-04-01T12:00:00Z","Future confirmation.",task_id=task["id"], plan_item_id=task["plan_item_id"],
                    appointment_at="2030-04-15T10:30:00-04:00")
    assert c.post("/v1/events",json=event.model_dump(mode="json")).status_code == 422
    assert c.get(BASE+"/tasks").json()[0]["state"] == "REQUESTED"


def test_scoped_immutable_plan_identifiers_survive_reset(c):
    def imported_plan():
        with connect(c.app.state.service.path) as db:
            return one(db,"SELECT id FROM plans WHERE profile_id='sarah'")["id"]
    old = imported_plan()
    c.post("/v1/demo/reset").raise_for_status()
    assert old == imported_plan()


def test_all_demo_injection_routes_replay(c):
    assert c.post("/v1/demo/environment/sarah").json()["created"]
    assert not c.post("/v1/demo/environment/sarah").json()["created"]
    c.post("/v1/demo/advance").raise_for_status()
    assert not c.post("/v1/demo/environment/sarah").json()["created"]


def test_unrelated_symptom_cannot_satisfy_plan_even_if_model_proposes_it(c):
    from app.model import MockModel

    class WrongConnection(MockModel):
        def review(self, ctx):
            plan = ctx["plans"][0]
            symptom = next(f for f in ctx["facts"] if f["category"] == "symptom")
            return {"candidates": [{"kind":"care_gap","action_type":"arrange_followup","plan_item_id":plan["id"],
                    "evidence":[{"id":plan["source_id"],"role":"clinician_instruction"},
                                {"id":symptom["source_id"],"role":"patient_report"}]}]}

    message(c, "I got a headache during lunch.", "unrelated").raise_for_status()
    c.app.state.service.model = WrongConnection()
    assert c.post(BASE+"/agent/review").json()["status"] == "rejected"
    assert c.get(BASE+"/tasks").json() == []


def test_alternate_condition_and_ingress_contract(c):
    body = fixture("daniel","letter-123","ehr","Clinic C","care_plan","2026-04-12T16:00:00Z",
                   "Arrange a clinic follow-up if headaches return.",care_plan_items=[{
                   "external_item_id":"followup","action_type":"arrange_followup","instruction":"Arrange a clinic follow-up.",
                   "due_date":"2026-04-20","trigger_conditions":["headaches return"]}]).model_dump(mode="json")
    first = c.post("/v1/events",json=body).json()
    replay = c.post("/v1/events",json=body).json()
    assert first["created"] and not replay["created"] and first["plan_items"] == replay["plan_items"]
    c.post("/v1/profiles/daniel/chat",json={"message":"I've had a headache this week.","client_message_id":"headache"}).raise_for_status()
    assert c.post("/v1/profiles/daniel/agent/review").json()["status"] == "accepted"
    task, = c.get("/v1/profiles/daniel/tasks").json()
    assert task["plan_item_id"] == first["plan_items"]["followup"] and task["due_date"] == "2026-04-20"
    assert not c.get(BASE+"/tasks").json()
