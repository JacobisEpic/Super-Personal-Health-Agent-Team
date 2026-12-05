"""Regression cases for consent, corrected evidence and simulated time."""
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.model import MockModel
from app.store import connect, one
from app.fixtures import fixture


@pytest.fixture
def c(tmp_path):
    with TestClient(create_app(tmp_path / "isolated.db", MockModel(), demo=True, auth="legacy")) as client:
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


def test_withdrawn_report_cannot_renew_proposal(c):
    message(c, REPORT, "original").raise_for_status()
    c.post(BASE+"/agent/review").raise_for_status()
    message(c, "Actually, I was not coughing at night.", "withdrawn").raise_for_status()
    assert c.post(BASE+"/agent/review").json()["status"] == "no_op"
    assert not c.get(BASE+"/tasks").json()[0]["evidence_current"]


def test_record_list_independent_of_recent_chat(c):
    for n in range(28):
        message(c, f"I had a headache this week. Entry {n}.", f"report-{n}").raise_for_status()
    records = c.get(BASE+"/sources?source_type=ehr").json()
    assert {r["id"] for r in records} == {"rec_a_discharge","rec_a_allergy","rec_a_pcp"}


def test_review_cannot_substitute_draft_during_consent(c):
    message(c, REPORT, "report").raise_for_status()
    c.post(BASE+"/agent/review").raise_for_status()
    before, = c.get(BASE+"/tasks").json()
    message(c, "Actually, I coughed at night once, not twice.", "correct").raise_for_status()
    c.post(BASE+"/agent/review").raise_for_status()
    after, = c.get(BASE+"/tasks").json()
    assert before["draft"] != after["draft"]
    approve = f"{BASE}/tasks/{before['id']}/approve"
    assert c.post(approve,json={"client_action_id":"stale","expected_revision":before["revision"]}).status_code == 409
    result = c.post(approve,json={"client_action_id":"fresh","expected_revision":after["revision"]}).json()
    assert result["state"] == "REQUESTED" and result["actions"][-1]["payload"]["draft"] == after["draft"]


def test_confirmation_advances_one_minute_and_checkpoint_replays(c):
    message(c, REPORT, "report").raise_for_status()
    c.post("/v1/demo/advance").raise_for_status()
    task, = c.get(BASE+"/tasks").json()
    c.post(f"{BASE}/tasks/{task['id']}/approve",json={"client_action_id":"ok"}).raise_for_status()
    result = c.post("/v1/demo/confirm",json={"profile_id":"sarah","task_id":task["id"],"client_action_id":"confirm-abc"}).json()
    clock = c.get("/v1/demo/state").json()["clock"]
    assert clock == "2026-04-14T12:01:00+00:00"
    assert c.get(BASE+"/sources/"+result["resolution_event_id"]).json()["occurred_at"] == clock
    replay = c.post("/v1/demo/advance").json()
    assert replay["clock"] == clock and replay["runs"] == [] and replay["injected_event_ids"] == []
    assert c.post("/v1/demo/environment/sarah").json()["created"]
    assert not c.post("/v1/demo/environment/sarah").json()["created"]


def test_future_correction_preserves_current_fact(c):
    mid, = message(c,REPORT,"report").json()["extracted_memory_ids"]
    event = fixture("sarah","future-correction","patient","Imported conversation","memory_correction",
                    "2030-01-01T12:00:00Z","Actually, I coughed only once.",correction_of=mid)
    assert c.post("/v1/events",json=event.model_dump(mode="json")).status_code == 422
    assert c.get(BASE+"/memory?kind=episodic").json()[0]["id"] == mid


def test_clinical_encounter_allowed_as_possible_context(c):
    class WithEncounterContext(MockModel):
        def review(self, ctx):
            payload = super().review(ctx).model_dump()
            payload["candidates"][0]["evidence"].append({"id": "rec_a_pcp", "role": "possible_context"})
            return payload

    message(c, REPORT, "report").raise_for_status()
    c.app.state.service.model = WithEncounterContext()
    res = c.post(BASE + "/agent/review").json()
    assert res["status"] == "accepted"
    task, = c.get(BASE + "/tasks").json()
    assert any(e["id"] == "rec_a_pcp" and e["role"] == "possible_context" for e in task["evidence"])


def test_failed_scheduled_review_retries_on_next_advance(c):
    from app.model import ModelFailure

    class Flaky(MockModel):
        def review(self, ctx):
            raise ModelFailure("timeout")

    message(c, REPORT, "report").raise_for_status()
    c.app.state.service.model = Flaky()
    first = c.post("/v1/demo/advance").json()
    assert any(r["status"] == "failed" for r in first["runs"])
    assert c.get(BASE + "/tasks").json() == []
    c.app.state.service.model = MockModel()
    retry = c.post("/v1/demo/advance").json()
    assert any(r["status"] == "accepted" for r in retry["runs"])
    assert len(c.get(BASE + "/tasks").json()) == 1


def test_casual_actually_message_creates_new_memory(c):
    res = message(c, "Actually, I had a headache today.", "casual-actually")
    assert res.status_code == 200
    assert len(res.json()["extracted_memory_ids"]) == 1


def test_different_symptom_with_sleep_does_not_overwrite_cough(c):
    cough_id, = message(c, REPORT, "cough-report").json()["extracted_memory_ids"]
    res = message(c, "Actually, I had a headache after sleeping.", "headache-after-sleep")
    assert res.status_code == 200
    headache_id, = res.json()["extracted_memory_ids"]
    active = {m["canonical_key"]: m["id"] for m in c.get(BASE + "/memory?kind=episodic").json()}
    assert active["cough"] == cough_id
    assert active["headache"] == headache_id


def test_unlinked_withdrawal_rejected_as_unmatched_correction(c):
    class UnlinkedWithdrawal(MockModel):
        def chat(self, text, ctx):
            out = super().chat(text, ctx).model_dump()
            for fact in out["facts"]:
                fact["correction_of"] = None
            return out

    message(c, REPORT, "cough-report").raise_for_status()
    c.post("/v1/demo/advance").raise_for_status()
    c.app.state.service.model = UnlinkedWithdrawal()
    res = message(c, "Actually, I was not coughing at night.", "unlinked-withdrawal")
    assert res.status_code == 503
    assert len(c.get(BASE + "/memory?kind=episodic").json()) == 1


def test_confirmation_text_is_human_readable(c):
    message(c, REPORT, "report").raise_for_status()
    c.post("/v1/demo/advance").raise_for_status()
    task, = c.get(BASE + "/tasks").json()
    c.post(f"{BASE}/tasks/{task['id']}/approve", json={"client_action_id": "ok"}).raise_for_status()
    confirmed = c.post("/v1/demo/confirm", json={"profile_id": "sarah", "task_id": task["id"], "client_action_id": "c1"}).json()
    record = c.get(BASE + "/sources/" + confirmed["resolution_event_id"]).json()
    assert record["payload"]["appointment_at"] == "2026-04-15T10:30:00-04:00"
    assert "April 15 at 10:30 AM EDT" in record["payload"]["text"]

