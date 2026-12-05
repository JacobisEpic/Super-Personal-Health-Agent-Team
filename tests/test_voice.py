"""Transport-level tests with stubbed HTTP. No test places a real call or touches the network."""
import socket
from datetime import date, time
from urllib.error import URLError

import pytest
from pydantic import ValidationError

from app import voice
from app.voice import (AppointmentRequest, CallLedger, CallStarted, VoiceAmbiguous, VoiceAuthError, VoiceClient,
                       VoiceConfig, VoiceConfigError, VoiceDisabled, VoiceDuplicate, VoicePollTimeout,
                       VoiceProviderError, demo_call_key, demo_request, evaluate, place_call)

ENV = {"VOICE_CALL_ENABLED": "true", "ELEVENLABS_API_KEY": "test-key", "ELEVENLABS_AGENT_ID": "agent_star",
       "ELEVENLABS_PHONE_NUMBER_ID": "phnum_1", "DEMO_CLINIC_PHONE_NUMBER": "+15550001234"}
TODAY = date(2026, 12, 5)  # Saturday
REQUEST = demo_request(TODAY)
STARTED = CallStarted(conversation_id="conv_1", call_sid="CA1")


class Transport:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def client(*responses, **env):
    return VoiceClient(VoiceConfig.from_env({**ENV, **env}), Transport(*responses))


def collection(**values):
    return {k: {"data_collection_id": k, "rationale": "", "value": v} for k, v in values.items()}


GOOD = dict(appointment_confirmed=True, appointment_date="2026-12-07", appointment_time="09:30",
            appointment_timezone="America/New_York", provider_name="Dr. Morgan", confirmation_reference="MOR-123",
            failure_reason=None)
TRANSCRIPT = [{"role": "agent", "time_in_call_secs": 0, "message": "Hi, I'm STAR calling for Grace Sebastien."},
              {"role": "user", "time_in_call_secs": 4, "message": "I can offer Monday December 7th at 9:30."},
              {"role": "agent", "time_in_call_secs": 8, "message": "Monday at 9:30 works. Can you confirm that?"},
              {"role": "user", "time_in_call_secs": 12, "message": "Yes, she's confirmed for Monday at 9:30, reference MOR-123."}]


def conversation(status="done", data=None, transcript=TRANSCRIPT, call_result="answered", **extra):
    body = {"agent_id": "agent_star", "conversation_id": "conv_1", "status": status, "transcript": transcript,
            "metadata": {"phone_call": {"type": "twilio", "call_sid": "CA1", "call_result": call_result,
                                        "direction": "outbound"}, "termination_reason": "end_call tool"},
            "conversation_initiation_client_data": {"dynamic_variables": REQUEST.dynamic_variables()}}
    if data is not None:
        body["analysis"] = {"call_successful": "success", "transcript_summary": "Booked.",
                            "data_collection_results": collection(**data)}
    return {**body, **extra}


# Configuration and request construction

def test_missing_credentials():
    config = VoiceConfig.from_env({"VOICE_CALL_ENABLED": "true"})
    with pytest.raises(VoiceConfigError, match="ELEVENLABS_API_KEY.*DEMO_CLINIC_PHONE_NUMBER"):
        config.check()
    c = client(ELEVENLABS_API_KEY="")
    with pytest.raises(VoiceConfigError):
        c.start_call(REQUEST)
    assert c.transport.calls == []


def test_disabled_blocks_calls_but_allows_dry_run():
    c = client(VOICE_CALL_ENABLED="false")
    c.config.check(live=False)
    with pytest.raises(VoiceDisabled):
        c.start_call(REQUEST)
    assert c.transport.calls == []


def test_dry_run_makes_no_request(monkeypatch, capsys):
    from scripts import voice_smoke
    monkeypatch.setattr(voice_smoke, "VoiceConfig", type("C", (), {"from_env": staticmethod(
        lambda: VoiceConfig.from_env({**ENV, "VOICE_CALL_ENABLED": "false"}))}))
    monkeypatch.setattr(voice, "urllib_transport", lambda *a: pytest.fail("network used"))
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("prompted"))
    assert voice_smoke.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "+1••••••1234" in out and "+15550001234" not in out and "test-key" not in out and "Grace Sebastien" in out


def test_resume_uses_original_request_and_works_with_dialing_disabled(tmp_path, monkeypatch, capsys):
    from scripts import voice_smoke
    ledger_path = tmp_path / "calls.json"
    CallLedger(ledger_path).update(demo_call_key(REQUEST), state="pending", conversation_id="conv_1", call_sid="CA1",
                                   request_date=str(TODAY))
    stub = client((200, conversation(data=GOOD)), VOICE_CALL_ENABLED="false")
    monkeypatch.setattr(voice_smoke, "LEDGER", ledger_path)
    monkeypatch.setattr(voice_smoke, "VoiceConfig", type("C", (), {"from_env": staticmethod(lambda: stub.config)}))
    monkeypatch.setattr(voice_smoke, "VoiceClient", lambda config: stub)
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("prompted"))
    assert voice_smoke.main(["--resume", "conv_1"]) == 0
    assert "Appointment confirmed" in capsys.readouterr().out
    assert [m for m, *_ in stub.transport.calls] == ["GET"]
    assert CallLedger(ledger_path).get(demo_call_key(REQUEST))["state"] == "confirmed"


def test_outbound_request_construction():
    c = client((200, {"success": True, "message": "ok", "conversation_id": "conv_1", "callSid": "CA1"}))
    started = c.start_call(REQUEST)
    assert (started.conversation_id, started.call_sid) == ("conv_1", "CA1")
    method, url, headers, body = c.transport.calls[0]
    assert (method, url) == ("POST", "https://api.elevenlabs.io/v1/convai/twilio/outbound-call")
    assert headers == {"xi-api-key": "test-key"}
    assert body["agent_id"] == "agent_star" and body["agent_phone_number_id"] == "phnum_1"
    assert body["to_number"] == "+15550001234"
    assert body["conversation_initiation_client_data"]["dynamic_variables"] == {
        "patient_name": "Grace Sebastien", "provider_name": "Dr. Morgan", "appointment_reason": "Routine clinician-requested follow-up",
        "preferred_window": "Weekday mornings", "caregiver_name": "Maya Sebastien", "current_date": "December 5, 2026",
        "timezone": "America/New_York", "scheduling_preferences": "None on file", "calendar_conflicts": "None on file",
        "scheduling_constraints": "Weekday mornings, December 6 through December 19, between 08:00 AM and 12:00 PM",
        "follow_up_deadline": "Saturday, December 19, 2026"}


def test_exact_dynamic_variable_names():
    assert tuple(REQUEST.dynamic_variables()) == voice.DYNAMIC_VARIABLES == (
        "patient_name", "provider_name", "appointment_reason", "preferred_window", "caregiver_name", "current_date", "timezone",
        "scheduling_preferences", "scheduling_constraints", "calendar_conflicts", "follow_up_deadline")


def test_destination_allowlisting():
    with pytest.raises(ValidationError):
        AppointmentRequest(**REQUEST.model_dump(), to_number="+15559999999")
    c = client(DEMO_CLINIC_PHONE_NUMBER="5550001234")
    with pytest.raises(VoiceConfigError, match="E.164"):
        c.start_call(REQUEST)
    assert c.transport.calls == []


# Initiation failures

@pytest.mark.parametrize("status", [401, 403])
def test_authentication_failure(status):
    with pytest.raises(VoiceAuthError):
        client((status, {"detail": {"status": "invalid_api_key"}})).start_call(REQUEST)


@pytest.mark.parametrize("response,error", [
    ((422, {"detail": [{"msg": "bad"}]}), VoiceProviderError),
    ((429, {"detail": "rate limited"}), VoiceProviderError),
    ((200, {"success": False, "message": "Twilio rejected number"}), VoiceProviderError),
    ((200, {"success": True, "message": "ok"}), VoiceAmbiguous),
    ((200, None), VoiceAmbiguous),
    ((200, "<html>gateway</html>"), VoiceAmbiguous),
    ((502, None), VoiceAmbiguous),
    (URLError(ConnectionRefusedError()), VoiceProviderError),
])
def test_provider_failures(response, error):
    with pytest.raises(error):
        client(response).start_call(REQUEST)


@pytest.mark.parametrize("exc", [socket.timeout("timed out"), TimeoutError(), URLError(TimeoutError()), ConnectionResetError()])
def test_ambiguous_initiation_is_not_retried(exc):
    c = client(exc, (200, {"success": True, "conversation_id": "conv_2"}))
    with pytest.raises(VoiceAmbiguous):
        c.start_call(REQUEST)
    assert len(c.transport.calls) == 1


# Polling

def poll(c, **kw):
    ticks = iter(range(0, 10000, 3))
    return c.wait_for_result("conv_1", interval=3, clock=lambda: next(ticks), pause=lambda s: None, **kw)


def test_polls_through_in_progress_and_delayed_analysis():
    phases = []
    c = client((200, conversation("initiated")), (200, conversation("in-progress")), (200, conversation("processing")),
               (200, conversation("done")), (200, conversation("done", data=GOOD)))
    result = poll(c, on_status=phases.append)
    assert result["analysis"]["call_successful"] == "success"
    assert phases == ["initiated", "in-progress", "analyzing", "done"]
    assert all(call[:2] == ("GET", "https://api.elevenlabs.io/v1/convai/conversations/conv_1") for call in c.transport.calls)


def test_polling_timeout():
    c = client(*[(200, conversation("in-progress"))] * 50)
    with pytest.raises(VoicePollTimeout, match="in-progress"):
        poll(c, timeout=30)


def test_polling_tolerates_transient_errors_but_not_auth():
    assert poll(client((503, None), URLError("reset"), (200, conversation("failed"))))["status"] == "failed"
    with pytest.raises(VoiceAuthError):
        poll(client((401, None)))


def test_rejects_foreign_conversation():
    with pytest.raises(VoiceProviderError, match="different conversation"):
        poll(client(*[(200, {**conversation("done", data=GOOD), "conversation_id": "other"})] * 20))


# Outcome validation

def outcome(**kw):
    return evaluate(conversation(**kw), REQUEST, STARTED, "agent_star")


def test_successful_extraction():
    result = outcome(data=GOOD)
    assert result.status == "confirmed", result.reasons
    assert (str(result.appointment_date), f"{result.appointment_time:%H:%M}") == ("2026-12-07", "09:30")
    assert result.confirmation_reference == "MOR-123"
    assert result.appointment_at.isoformat() == "2026-12-07T09:30:00-05:00"
    assert "Receptionist: Yes, she's confirmed" in result.evidence_excerpt and result.evidence_excerpt.startswith("STAR:")


def test_timezone_alias_and_string_boolean_accepted():
    assert outcome(data={**GOOD, "appointment_confirmed": "true", "appointment_timezone": "EST"}).status == "confirmed"


def test_unconfirmed_offer():
    offer = TRANSCRIPT[:2] + [{"role": "agent", "time_in_call_secs": 6, "message": "Let me check with the family."}]
    result = outcome(data={**GOOD, "appointment_confirmed": False, "failure_reason": "Awaiting family"}, transcript=offer)
    assert result.status == "not_confirmed" and result.appointment_at is None
    # The agent claims confirmation but the receptionist only offered a slot.
    assert outcome(data=GOOD, transcript=offer).reasons == ["no_explicit_receptionist_confirmation"]
    negated = TRANSCRIPT[:3] + [{"role": "user", "time_in_call_secs": 9, "message": "Sorry, I can't confirm that yet."}]
    assert outcome(data=GOOD, transcript=negated).status == "review_required"
    for promise in ("I'll call you back to confirm.", "Booked tentatively, we will confirm tomorrow.",
                    "We'll follow up and confirm the time.", "I'll follow up with Dr. Morgan to confirm Monday at 9:30."):
        deferred = TRANSCRIPT[:3] + [{"role": "user", "time_in_call_secs": 9, "message": promise}]
        assert outcome(data=GOOD, transcript=deferred).reasons == ["no_explicit_receptionist_confirmation"]
    reminder = TRANSCRIPT[:3] + [{"role": "user", "time_in_call_secs": 9,
                                  "message": "She's booked for Monday at 9:30. We'll follow up with a reminder."}]
    assert outcome(data=GOOD, transcript=reminder).status == "confirmed"


@pytest.mark.parametrize("field,value,reason", [
    ("appointment_date", None, "invalid_or_missing_date"), ("appointment_date", "next Monday", "invalid_or_missing_date"),
    ("appointment_time", "", "invalid_or_missing_time"), ("appointment_time", "25:00", "invalid_or_missing_time"),
    ("appointment_timezone", "Mars/Base", "invalid_or_missing_timezone"),
    ("appointment_confirmed", None, "appointment_confirmed_missing"),
    ("failure_reason", "No availability", "contradictory_failure_reason"),
])
def test_missing_or_invalid_fields(field, value, reason):
    result = outcome(data={**GOOD, field: value})
    assert result.status == "review_required" and reason in result.reasons and result.appointment_at is None


@pytest.mark.parametrize("change,reason", [
    ({"appointment_time": "14:00"}, "time_outside_authorized_window"),
    ({"appointment_date": "2026-12-12"}, "weekend_not_authorized"),
    ({"appointment_date": "2027-01-15"}, "date_outside_authorized_range"),
    ({"appointment_date": "2026-12-04"}, "date_outside_authorized_range"),
    ({"appointment_timezone": "America/Los_Angeles"}, "timezone_outside_authorized"),
    ({"provider_name": "Dr. Smith"}, "provider_mismatch"),
])
def test_outside_authorized_preferences(change, reason):
    result = outcome(data={**GOOD, **change})
    assert result.status == "review_required" and reason in result.reasons


@pytest.mark.parametrize("kw,reason", [
    ({"status": "failed", "data": {}}, "call_failed"),
    ({"call_result": "no_answer", "transcript": TRANSCRIPT[:1], "data": GOOD}, "call_no_answer"),
    ({"call_result": "voicemail", "data": GOOD}, "call_voicemail"),
    ({"transcript": TRANSCRIPT[:1], "data": GOOD}, "no_receptionist_response"),
])
def test_failed_or_unanswered_call(kw, reason):
    result = outcome(**kw)
    assert result.status == "call_failed" and result.reasons == [reason]


def test_result_must_belong_to_original_call():
    other = evaluate(conversation(data=GOOD), REQUEST, CallStarted(conversation_id="conv_1", call_sid="CA_other"), "agent_star")
    assert other.status == "review_required" and other.reasons == ["call_sid_mismatch"]
    swapped = conversation(data=GOOD)
    swapped["conversation_initiation_client_data"]["dynamic_variables"] = {"patient_name": "Someone Else"}
    assert evaluate(swapped, REQUEST, STARTED, "agent_star").reasons == ["dynamic_variables_mismatch"]


# Duplicate prevention at the place_call boundary

def test_duplicate_call_prevention(tmp_path):
    ledger = CallLedger(tmp_path / "calls.json")
    c = client((200, {"success": True, "conversation_id": "conv_1", "callSid": "CA1"}))
    assert place_call(c, ledger, "task_1", REQUEST).conversation_id == "conv_1"
    with pytest.raises(VoiceDuplicate):
        place_call(c, ledger, "task_1", REQUEST)
    assert len(c.transport.calls) == 1
    reopened = CallLedger(tmp_path / "calls.json").get("task_1")
    assert reopened["state"] == "pending" and reopened["conversation_id"] == "conv_1"


def test_ambiguous_failure_keeps_reservation_definite_failure_frees_it(tmp_path):
    ledger = CallLedger(tmp_path / "calls.json")
    with pytest.raises(VoiceAmbiguous):
        place_call(client(socket.timeout()), ledger, "task_1", REQUEST)
    assert ledger.get("task_1")["state"] == "ambiguous"
    with pytest.raises(VoiceDuplicate):
        place_call(client(), ledger, "task_1", REQUEST)
    with pytest.raises(VoiceAuthError):
        place_call(client((401, None)), ledger, "task_2", REQUEST)
    assert ledger.get("task_2") is None
    with pytest.raises(VoiceDisabled):
        place_call(client(VOICE_CALL_ENABLED="false"), ledger, "task_3", REQUEST)
    assert ledger.get("task_3") is None


def test_separate_ledger_instances_reserve_a_key_once(tmp_path):
    import threading
    path, wins, barrier = tmp_path / "calls.json", [], threading.Barrier(8)

    def race():
        ledger = CallLedger(path)  # own threading lock, like a second process
        barrier.wait()
        try:
            ledger.reserve("demo")
            wins.append(1)
        except VoiceDuplicate:
            pass
    threads = [threading.Thread(target=race) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins == [1]


# Development-only browser page

def demo_app(tmp_path, *responses, **env):
    from scripts.voice_demo import create_app
    c = client(*responses, **env)
    return create_app(c.config, c, tmp_path / "calls.json", poll_timeout=0), c


def test_demo_page_requires_acknowledgement_and_blocks_duplicates(tmp_path):
    from fastapi.testclient import TestClient
    app, c = demo_app(tmp_path, (200, {"success": True, "conversation_id": "conv_1", "callSid": "CA1"}),
                      *[(200, conversation("in-progress"))] * 5)
    with TestClient(app) as http:
        assert http.get("/api/state").json()["destination"] == "+1••••••1234"
        assert http.post("/api/call", json={"acknowledged_real_call": False}).status_code == 422
        assert http.post("/api/call", json={"acknowledged_real_call": True, "to_number": "+15559999999"}).status_code == 422
        assert http.post("/api/call", json={"acknowledged_real_call": True}).json() == {"conversation_id": "conv_1"}
        assert http.post("/api/call", json={"acknowledged_real_call": True}).status_code == 409
    assert [call[0] for call in c.transport.calls].count("POST") == 1


def test_demo_page_disabled(tmp_path):
    from fastapi.testclient import TestClient
    app, c = demo_app(tmp_path, VOICE_CALL_ENABLED="false")
    with TestClient(app) as http:
        assert http.post("/api/call", json={"acknowledged_real_call": True}).status_code == 503
    assert c.transport.calls == []


def test_demo_page_refuses_a_call_already_placed_by_the_smoke_test(tmp_path):
    from fastapi.testclient import TestClient
    CallLedger(tmp_path / "calls.json").reserve(demo_call_key(demo_request()))
    app, c = demo_app(tmp_path, (200, {"success": True, "conversation_id": "conv_2"}))
    with TestClient(app) as http:
        assert http.post("/api/call", json={"acknowledged_real_call": True}).status_code == 409
    assert c.transport.calls == []


def test_live_agent_data_collection_is_mapped_and_parsed():
    """The configured STAR agent collects scheduling_status / confirmed_* and no timezone or year."""
    live = dict(scheduling_status="scheduled", confirmed_date="2024-12-07", confirmed_time="9:30 AM",
                confirmed_provider="Dr. Morgan", clinic_notes="none")
    outcome = evaluate(conversation(analysis={"call_successful": "success", "data_collection_results": collection(**live)}),
                       REQUEST, STARTED, "agent_star")
    assert outcome.status == "confirmed" and str(outcome.appointment_at) == "2026-12-07 09:30:00-05:00"
    for status, expected in [("need_to_call_back", "not_confirmed"), ("no_availability", "not_confirmed")]:
        refused = evaluate(conversation(analysis={"data_collection_results": collection(**{**live, "scheduling_status": status})}),
                           REQUEST, STARTED, "agent_star")
        assert refused.status == expected and status in refused.reasons
    assert voice._clock("14:05") == time(14, 5) and voice._clock("12 p.m.") == time(12) and voice._clock("9") is None


def test_dial_reply_without_success_flag_is_ambiguous_and_unspoken_year_rolls_over():
    with pytest.raises(VoiceAmbiguous):
        client((200, {"conversation_id": "conv_1"})).start_call(REQUEST)
    assert voice._day("January 5", REQUEST) == voice._day("January 5", REQUEST, {2027}) == date(2027, 1, 5)
    assert voice._day("January 5, 2026", REQUEST) == date(2026, 1, 5)
    # A year said on the call is used, never replaced by the next occurrence; two different years are not guessed.
    assert voice._day("December 7", REQUEST, {2027}) == date(2027, 12, 7)
    assert voice._day("December 7", REQUEST, {2026, 2027}) is None
    assert voice._day("2024-12-07", REQUEST) == date(2026, 12, 7) and voice._day("2024-12-07", REQUEST, {2024}) == date(2024, 12, 7)


def test_a_spoken_year_that_differs_from_the_request_is_not_confirmed():
    live = dict(scheduling_status="scheduled", confirmed_date="December 7", confirmed_time="9:30 AM", confirmed_provider="Dr. Morgan")
    turns = [{"role": "agent", "message": "Can you confirm that?"},
             {"role": "user", "message": "Yes, confirmed for December 7th, 2027 at 9:30."}]
    outcome = evaluate(conversation(transcript=turns, analysis={"call_successful": "success",
                                                                "data_collection_results": collection(**live)}),
                       REQUEST, STARTED, "agent_star")
    assert outcome.status == "review_required" and "date_outside_authorized_range" in outcome.reasons


LIVE_12 = dict(appointment_confirmed=True, appointment_date="2026-12-07", appointment_time="09:30", appointment_timezone=None,
               clinic_notes=None, confirmation_reference=None, confirmed_date="2026-12-07", confirmed_provider="Dr. Morgan",
               confirmed_time="09:30 AM", failure_reason=None, provider_name="Dr. Morgan", scheduling_status="scheduled")


def test_published_agent_null_timezone_uses_the_request_zone_but_a_stated_zone_must_match():
    """Shape of the first live call through the published agent: both field sets, timezone null."""
    def run(**changes):
        results = collection(**{**LIVE_12, **changes})
        return evaluate(conversation(analysis={"call_successful": "success", "data_collection_results": results}),
                        REQUEST, STARTED, "agent_star")
    outcome = run()
    assert outcome.status == "confirmed" and str(outcome.appointment_at) == "2026-12-07 09:30:00-05:00"
    assert run(appointment_timezone="America/Chicago").reasons == ["timezone_outside_authorized"]
    assert run(appointment_timezone="Mars/Base").reasons == ["invalid_or_missing_timezone"]


def test_a_plain_yes_confirms_only_after_the_agent_asks_to_confirm_a_specific_time():
    """Shapes of the live calls: "Yes." to the opening "Can I book ...?" is agreement, not a booking. A yes to STAR's
    request to confirm a named day and time is. ElevenLabs' own success flag is kept for diagnostics and decides nothing."""
    def run(turns, flag="failure"):
        return evaluate(conversation(transcript=turns, analysis={"call_successful": flag,
                                                                 "data_collection_results": collection(**LIVE_12)}),
                        REQUEST, STARTED, "agent_star")
    opening = [{"role": "agent", "message": "Can I book Grace Sebastien for Monday, December 7, 2026 at 9:30 AM with Dr. Morgan?"},
               {"role": "user", "message": "Yes."}]
    bare = run(opening + [{"role": "agent", "message": "Great, thank..."}, {"role": "user", "message": "It's always."}])
    assert bare.status == "review_required" and bare.reasons == ["no_explicit_receptionist_confirmation"]
    vague = run(opening + [{"role": "agent", "message": "Could you please confirm the booking?"}, {"role": "user", "message": "Uh, yes."}])
    assert vague.reasons == ["no_explicit_receptionist_confirmation"]
    asked = run(opening + [{"role": "agent", "message": "Thank you. Can you confirm Monday, December 7 at 9:30 AM with Dr. Morgan?"},
                           {"role": "user", "message": "Uh, yes."}])
    assert asked.status == "confirmed" and asked.call_successful == "failure" and "Receptionist: Uh, yes." in asked.evidence_excerpt
    declined = run(opening + [{"role": "agent", "message": "Can you confirm Monday, December 7 at 9:30 AM?"},
                              {"role": "user", "message": "No, Monday is full."}])
    assert declined.status == "review_required"
    other_day = run(opening + [{"role": "agent", "message": "Can you confirm Thursday, December 10 at 9:30 AM?"},
                               {"role": "user", "message": "Yes."}])
    assert other_day.reasons == ["transcript_names_a_different_day"]
