"""Voice as a transport for an approved appointment request. HTTP is stubbed; no test places a call."""
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.model import MockModel
from app.voice import VoiceConfig
from app.voice_transport import VoiceTransport
from tests.test_voice import ENV, collection

EMILY, DANIEL, B = {"X-Acting-User": "emily"}, {"X-Acting-User": "daniel"}, "/v1/profiles/grace"
APPROVED = dict(appointment_confirmed=True, appointment_date="2026-04-17", appointment_time="09:00",
                appointment_timezone="America/New_York", provider_name="Dr. Rivera", confirmation_reference="RIV-42",
                failure_reason=None)
TURNS = [{"role": "agent", "message": "Can you confirm that time for Grace Sebasten?"},
         {"role": "user", "message": "Yes, she's confirmed, reference RIV-42."}]


class ElevenLabs:
    """Stub provider: counts dials and serves whatever conversation the test sets."""

    def __init__(self):
        self.dials, self.sent, self.lookups, self.start, self.conversation = 0, None, 0, None, {"status": "in-progress"}

    def __call__(self, method, url, headers, body, timeout):
        if method == "POST":
            self.dials, self.sent = self.dials + 1, body
            if isinstance(self.start, BaseException):
                raise self.start
            return self.start or (200, {"success": True, "conversation_id": "conv_9", "callSid": "CA9"})
        self.lookups += 1
        return 200, {"conversation_id": "conv_9", "agent_id": "agent_star", **self.conversation}

    def finish(self, data=APPROVED, turns=TURNS, call_result="answered"):
        self.conversation = {"status": "done", "transcript": turns,
                             "metadata": {"phone_call": {"call_sid": "CA9", "call_result": call_result}},
                             "analysis": {"call_successful": "success", "data_collection_results": collection(**data)}}


@pytest.fixture
def api():
    return ElevenLabs()


def app_client(tmp_path, api, **env):
    voice = VoiceTransport(VoiceConfig.from_env({**ENV, **env}), tmp_path / "calls.json", api)
    return TestClient(create_app(tmp_path / "sebasten.db", MockModel(), demo=True, interval=3600, voice=voice))


@pytest.fixture
def c(tmp_path, api):
    with app_client(tmp_path, api) as client:
        yield client


def prepared(c, slot="slot_rv_2"):
    c.post("/v1/demo/advance", headers=EMILY, json={}).raise_for_status()
    task, = c.get(B + "/tasks", headers=EMILY).json()
    res = c.post(f"{B}/tasks/{task['id']}/request", headers=EMILY, json={"slot_id": slot})
    res.raise_for_status()
    return res.json()["task"]


def approve(c, task, transport="voice", key="approve"):
    body = {"client_action_id": key, "expected_revision": task["revision"]}
    return c.post(f"{B}/tasks/{task['id']}/approve", headers=EMILY, json={**body, **({"transport": transport} if transport else {})})


def tick(c):
    c.app.state.service.tick()
    return c.get(B + "/tasks", headers=EMILY).json()[0]


def saved(c):
    return [m for m in c.get(B + "/memory?kind=semantic", headers=EMILY).json() if m["category"] == "appointment"]


def texts(c):
    return [m["content"] for m in c.get(B + "/messages", headers=EMILY).json()]


def test_approval_calls_once_and_worker_records_the_confirmed_appointment(c, api):
    task = prepared(c)
    assert c.get("/health").json()["voice_enabled"] is True and api.dials == 0
    called = approve(c, task).json()
    assert called["state"] == "REQUESTED" and called["voice"]["state"] == "pending" and called["voice"]["conversation_id"] == "conv_9"
    variables = api.sent["conversation_initiation_client_data"]["dynamic_variables"]
    assert api.sent["to_number"] == "+15550001234" and variables["provider_name"] == "Dr. Elena Rivera"
    assert variables["preferred_window"] == "Friday, April 17, 2026 at 9:00 AM" and "prefers morning appointments" in variables["scheduling_preferences"] and \
        variables["scheduling_constraints"].startswith("Only Friday, April 17, 2026 at 9:00 AM.") and variables["current_date"] == "April 14, 2026"
    assert "SYN-GS-48213" not in str(api.sent) and any("calling the office now at +1" in t for t in texts(c))
    requested = next(a for a in called["actions"] if a["event_type"] == "REQUESTED")
    assert requested["actor"] == "voice call" and requested["payload"]["conversation_id"] == "conv_9"
    assert approve(c, task).json()["state"] == "REQUESTED" and approve(c, task, key="again").status_code == 409
    assert tick(c)["state"] == "REQUESTED" and api.lookups == 1  # Still in progress.
    api.finish()
    done = tick(c)
    assert done["state"] == "RESOLVED" and done["voice"]["state"] == "confirmed" and api.dials == 1
    lookups = api.lookups
    assert tick(c)["state"] == "RESOLVED" and api.lookups == lookups  # Settled calls are not polled again.
    assert any("Phone confirmation" in t and "Friday, April 17 at 9:00 AM" in t and "RIV-42" in t and "saved" in t for t in texts(c))
    memory = c.get(B + "/memory?kind=semantic", headers=EMILY).json()
    assert any(m["category"] == "appointment" and "April 17" in m["content"] for m in memory)
    assert c.get(f"{B}/tasks/{task['id']}/request", headers=EMILY).json()["request"]["status"] == "confirmed"


def test_default_and_disabled_keep_the_simulated_desk(tmp_path, api):
    with app_client(tmp_path, api) as c:
        task = prepared(c)
        assert approve(c, task, None).json()["voice"] is None
        done = c.post("/v1/demo/confirm", headers=EMILY, json={"client_action_id": "conf", "profile_id": "grace", "task_id": task["id"]})
        assert done.json()["state"] == "RESOLVED" and api.dials == 0
    with app_client(tmp_path / "off", api, VOICE_CALL_ENABLED="false") as c:
        task = prepared(c)
        assert c.get("/health").json()["voice_enabled"] is False
        assert approve(c, task).status_code == 409 and api.dials == 0
        assert approve(c, task, "simulated", "sim").json()["state"] == "REQUESTED"


def test_different_time_needs_renewed_approval(c, api):
    task = prepared(c)
    approve(c, task).raise_for_status()
    api.finish({**APPROVED, "appointment_date": "2026-04-20", "appointment_time": "08:30"})
    waiting = tick(c)
    assert waiting["state"] == "REQUESTED" and waiting["voice"]["state"] == "needs_approval"
    assert waiting["voice"]["proposed_label"] == "Monday, April 20 at 8:30 AM"
    assert any("offered Monday, April 20 at 8:30 AM instead" in t for t in texts(c))
    assert not saved(c)
    path = f"{B}/tasks/{task['id']}/voice/approve"
    assert c.post(path, headers=DANIEL, json={"client_action_id": "x", "proposed_at": waiting["voice"]["proposed_at"]}).status_code == 403
    assert c.post(path, headers=EMILY, json={"client_action_id": "x", "proposed_at": "2026-04-21T08:30:00-04:00"}).status_code == 409
    body = {"client_action_id": "renew", "proposed_at": waiting["voice"]["proposed_at"]}
    done = c.post(path, headers=EMILY, json=body).json()
    assert done["state"] == "RESOLVED" and c.post(path, headers=EMILY, json=body).json()["state"] == "RESOLVED"
    assert [a["event_type"] for a in done["actions"]] == ["APPROVED", "REQUESTED", "REAPPROVED", "CONFIRMED", "RESOLVED"]
    memory = c.get(B + "/memory?kind=semantic", headers=EMILY).json()
    assert any("April 20 at 8:30 AM" in m["content"] for m in memory) and api.dials == 1
    with_slots = c.get(f"{B}/tasks/{task['id']}/request", headers=EMILY).json()["request"]
    assert with_slots["slot_id"] == "slot_rv_3" and with_slots["status"] == "confirmed"


def test_declined_change_and_unconfirmed_calls_leave_the_task_for_follow_up(c, api):
    task = prepared(c)
    approve(c, task).raise_for_status()
    api.finish({**APPROVED, "appointment_time": "11:00"})
    assert tick(c)["voice"]["state"] == "needs_approval"
    declined = c.post(f"{B}/tasks/{task['id']}/voice/decline", headers=EMILY, json={"client_action_id": "no"}).json()
    assert declined["state"] == "REQUESTED" and declined["voice"]["state"] == "follow_up"
    assert not saved(c) and api.dials == 1
    # The non-voice path can still finish the request.
    done = c.post("/v1/demo/confirm", headers=EMILY, json={"client_action_id": "conf", "profile_id": "grace", "task_id": task["id"]})
    assert done.json()["state"] == "RESOLVED"


@pytest.mark.parametrize("finish,reason", [
    (dict(data={**APPROVED, "appointment_confirmed": False, "failure_reason": "no openings"}), "not_confirmed"),
    (dict(call_result="voicemail"), "call_voicemail"),
    (dict(turns=[TURNS[0], {"role": "user", "message": "I'll call you back to confirm."}]), "no_explicit_receptionist_confirmation"),
    (dict(data={**APPROVED, "provider_name": "Dr. Chen"}), "provider_mismatch")])
def test_invalid_outcomes_never_resolve(c, api, finish, reason):
    task = prepared(c)
    approve(c, task).raise_for_status()
    api.finish(**finish)
    after = tick(c)
    assert after["state"] == "REQUESTED" and after["voice"]["state"] == "follow_up" and reason in after["voice"]["reasons"]
    assert any("did not confirm an appointment" in t for t in texts(c))
    assert not saved(c) and api.dials == 1


def test_definite_failure_rejects_approval_and_ambiguous_failure_never_redials(c, api):
    task = prepared(c)
    api.start = (401, {"detail": "bad key"})
    assert approve(c, task).status_code == 502
    assert c.get(B + "/tasks", headers=EMILY).json()[0]["state"] == "PROPOSED"
    api.start = TimeoutError()
    unsure = approve(c, task, key="second").json()
    assert unsure["state"] == "REQUESTED" and unsure["voice"]["reasons"] == ["ambiguous_initiation"] and api.dials == 2
    assert tick(c)["voice"]["state"] == "follow_up" and api.lookups == 0
    assert any("will not call again automatically" in t for t in texts(c))


def test_restart_resumes_polling_and_a_lost_commit_adopts_the_call(tmp_path, api):
    with app_client(tmp_path, api) as c:
        task = prepared(c)
        c.app.state.service.voice.ledger.update(task["id"], state="pending", conversation_id="conv_9", call_sid="CA9")
        assert approve(c, task).json()["voice"]["conversation_id"] == "conv_9" and api.dials == 0
    api.finish()
    with app_client(tmp_path, api) as c:
        assert tick(c)["state"] == "RESOLVED" and api.dials == 0


def test_unfinished_call_times_out_to_follow_up(c, api):
    task = prepared(c)
    approve(c, task).raise_for_status()
    c.app.state.service.voice.poll_timeout = 0
    after = tick(c)
    assert after["state"] == "REQUESTED" and after["voice"]["reasons"] == ["poll_timeout"]


def test_changed_time_already_booked_goes_to_follow_up(c, api):
    task = prepared(c)
    approve(c, task).raise_for_status()
    api.finish({**APPROVED, "appointment_date": "2026-04-20", "appointment_time": "08:30"})
    waiting = tick(c)
    c.post("/v1/demo/slots/slot_rv_3/unavailable", headers=EMILY).raise_for_status()
    body = {"client_action_id": "renew", "proposed_at": waiting["voice"]["proposed_at"]}
    after = c.post(f"{B}/tasks/{task['id']}/voice/approve", headers=EMILY, json=body).json()
    assert after["state"] == "REQUESTED" and after["voice"]["state"] == "follow_up" and not saved(c)
    assert c.get(f"{B}/tasks/{task['id']}/request", headers=EMILY).json()["request"]["slot_id"] == "slot_rv_2"


def test_stage_phase_and_call_evidence_follow_the_actual_call(c, api):
    task = prepared(c)
    assert task["stage"] == "ready_for_approval"
    assert c.get(f"{B}/tasks/{task['id']}/voice", headers=EMILY).status_code == 404
    assert approve(c, task).json()["stage"] == "calling"
    api.conversation = {"status": "processing"}
    c.app.state.service.tick()
    waiting, = c.get(B + "/tasks", headers=EMILY).json()
    assert (waiting["stage"], waiting["voice"]["phase"], waiting["state"]) == ("waiting", "processing", "REQUESTED")
    api.finish()
    api.conversation["metadata"].update(start_time_unix_secs=1796480833, call_duration_secs=19)
    c.app.state.service.tick()
    done, = c.get(B + "/tasks", headers=EMILY).json()
    assert done["stage"] == "confirmed"
    call = c.get(f"{B}/tasks/{task['id']}/voice", headers=EMILY).json()
    assert call["outcome"]["status"] == "confirmed" and [t["role"] for t in call["outcome"]["transcript"]] == ["agent", "user"]
    assert call["timings"]["call_duration_secs"] == 19 and call["timings"]["total_secs"] >= 0
    assert c.get(f"{B}/tasks/{task['id']}/voice", headers=DANIEL).status_code == 403


def test_failed_call_is_unable_to_confirm_and_saves_nothing(c, api):
    task = prepared(c)
    approve(c, task)
    api.conversation = {"status": "failed", "metadata": {"phone_call": {"call_sid": "CA9", "call_result": "no_answer"}}}
    c.app.state.service.tick()
    failed, = c.get(B + "/tasks", headers=EMILY).json()
    assert (failed["stage"], failed["state"], failed["resolution_event_id"]) == ("unable_to_confirm", "REQUESTED", None)
    assert not c.get(B + "/memory", headers=EMILY, params={"kind": "semantic"}).json() or \
        all(m["category"] != "appointment" for m in c.get(B + "/memory", headers=EMILY).json())
    assert approve(c, task, key="again").status_code == 409 and api.dials == 1


def test_real_calendar_moves_the_fictional_timeline_onto_upcoming_dates(tmp_path, api):
    from datetime import date, datetime
    voice = VoiceTransport(VoiceConfig.from_env(ENV), tmp_path / "calls.json", api)
    with TestClient(create_app(tmp_path / "real.db", MockModel(), demo=True, interval=3600, voice=voice, calendar="real")) as c:
        task = prepared(c)
        today = date.today()
        options = c.post(f"{B}/tasks/{task['id']}/coordinate", headers=EMILY).json()["options"]
        starts = [datetime.fromisoformat(o["starts_at"]) for o in options]
        assert starts and all(0 < (s.date() - today).days <= 21 for s in starts)
        chosen = datetime.fromisoformat(next(o["starts_at"] for o in options if o["slot_id"] == "slot_rv_2"))
        assert (chosen.weekday(), chosen.hour, chosen.minute) == (4, 9, 0)
        approve(c, task)
        variables = api.sent["conversation_initiation_client_data"]["dynamic_variables"]
        assert variables["current_date"] == f"{today:%B} {today.day}, {today.year}"
        assert variables["preferred_window"] == f"Friday, {chosen:%B} {chosen.day}, {chosen.year} at 9:00 AM"
        api.finish({"scheduling_status": "scheduled", "confirmed_date": chosen.date().replace(year=2024).isoformat(),
                    "confirmed_time": "9:00 AM", "confirmed_provider": "Dr. Rivera", "clinic_notes": None})
        c.app.state.service.tick()
        done, = c.get(B + "/tasks", headers=EMILY).json()
        assert done["stage"] == "confirmed"
        saved = c.get(B + "/sources", headers=EMILY, params={"source_type": "mock_provider"}).json()[0]
        assert datetime.fromisoformat(saved["payload"]["appointment_at"]) == chosen


def test_ingestion_cannot_impersonate_a_phone_confirmation_and_passed_times_are_not_offered(c, api):
    task = prepared(c)
    approve(c, task)
    event = {"schema_version": 1, "profile_id": "grace", "source_type": "mock_provider", "source_name": "Phone call to scheduling desk",
             "external_id": "fake", "event_type": "provider_confirmation", "occurred_at": "2026-04-14T12:00:30+00:00",
             "payload": {"text": "Confirmed.", "task_id": task["id"], "plan_item_id": task["plan_item_id"],
                         "appointment_at": "2026-04-17T09:00:00-04:00"}}
    assert c.post("/v1/events", json=event).status_code == 422
    api.finish({**APPROVED, "appointment_date": "2026-04-14", "appointment_time": "07:00"})
    passed = tick(c)
    assert (passed["stage"], passed["voice"]["reasons"]) == ("unable_to_confirm", ["offered_time_is_before_the_review_clock"])
    assert not saved(c)
