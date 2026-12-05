"""The application clock: scenario dates follow the real date at reset, demo time runs and advances, and the voice
call, proactive review, appointment validation and simulated desk all read the same clock."""
from datetime import datetime

from fastapi.testclient import TestClient
import pytest

from app import clock
from app.main import create_app
from app.model import MockModel
from app.store import connect, one, rows
from app.voice import VoiceConfig
from app.voice_transport import VoiceTransport
from tests.test_voice import ENV
from tests.test_voice_workflow import APPROVED, MAYA, ElevenLabs, approve, saved, tick

SARAH, B = {"X-Acting-User": "sarah"}, "/v1/profiles/raj"
TODAY = "2026-12-05T14:30:00+00:00"  # Saturday, December 5, 2026 at 9:30 a.m. Eastern.


@pytest.fixture
def today(fixed_clock):
    fixed_clock.at = datetime.fromisoformat(TODAY)
    return fixed_clock


@pytest.fixture
def api():
    return ElevenLabs()


@pytest.fixture
def c(tmp_path, today, api):
    voice = VoiceTransport(VoiceConfig.from_env(ENV), tmp_path / "calls.json", api)
    with TestClient(create_app(tmp_path / "star.db", MockModel(), demo=True, interval=3600, voice=voice)) as client:
        yield client


def state(c):
    return c.get("/v1/demo/state", headers=MAYA).json()


def options(c):
    c.post("/v1/demo/advance", headers=MAYA, json={}).raise_for_status()
    task, = c.get(B + "/tasks", headers=MAYA).json()
    return task, c.post(f"{B}/tasks/{task['id']}/coordinate", headers=MAYA).json()["options"]


def test_scenario_is_anchored_to_the_real_date_at_reset(c):
    s = state(c)
    assert s["clock"] == s["anchor"] == TODAY and s["timezone"] == "America/New_York"
    with connect(c.app.state.service.path) as db:
        sources = {r["external_id"]: r for r in rows(db, "SELECT external_id, occurred_at, payload FROM sources")}
        plan = one(db, "SELECT due_date FROM plans WHERE profile_id='sarah'")
    assert plan["due_date"] == "2026-12-07"  # Discharge follow-up deadline: two days after reset.
    assert "night of December 4 to 5" in sources["wear_d_sleep"]["payload"]["text"]
    assert all(r["occurred_at"] <= TODAY for r in sources.values())
    assert any(r["occurred_at"].startswith("2026-11") for r in sources.values())
    assert not any("April" in str(r["payload"]) for r in sources.values())


def test_every_appointment_option_is_a_future_weekday(c):
    task, found = options(c)
    assert task["due_date"] == "2026-12-20"
    now = datetime.fromisoformat(state(c)["clock"])
    assert found and all(datetime.fromisoformat(o["starts_at"]) > now for o in found)
    assert all(clock.local(o["starts_at"]).weekday() < 5 for o in found)
    assert [o["label"] for o in found][:1] == ["Wednesday, December 9 at 3:30 PM"]


def test_demo_time_runs_advances_to_next_morning_and_reset_reanchors(c, today):
    today.advance(minutes=10)
    assert state(c)["clock"] == "2026-12-05T14:40:00+00:00"
    moved = c.post("/v1/demo/advance", headers=MAYA, json={}).json()
    assert moved["clock"] == "2026-12-06T13:00:00+00:00"  # 8 a.m. Eastern the next day, without waiting.
    assert "raj" in {r["profile_id"] for r in moved["runs"]}
    assert c.post("/v1/demo/advance", headers=MAYA, json={}).json()["clock"] >= moved["clock"]  # Never moves back.
    today.advance(days=3)
    c.post("/v1/demo/reset", headers=MAYA, json={}).raise_for_status()
    assert state(c)["anchor"] == state(c)["clock"] == "2026-12-08T14:40:00+00:00"


def test_slots_that_pass_while_the_demo_runs_are_no_longer_offered(c, today):
    task, found = options(c)
    first = found[0]
    today.at = datetime.fromisoformat(first["starts_at"])
    still = c.post(f"{B}/tasks/{task['id']}/coordinate", headers=MAYA).json()["options"]
    assert first["slot_id"] not in [o["slot_id"] for o in still]
    assert c.post(f"{B}/tasks/{task['id']}/request", headers=MAYA, json={"slot_id": first["slot_id"]}).status_code == 409


def test_voice_call_and_simulated_desk_use_the_application_clock(c, api):
    task, found = options(c)
    slot = next(o for o in found if o["slot_id"] == "slot_rv_2")
    chosen = c.post(f"{B}/tasks/{task['id']}/request", headers=MAYA, json={"slot_id": "slot_rv_2"}).json()["task"]
    assert approve(c, chosen).json()["voice"]["state"] == "pending"
    variables = api.sent["conversation_initiation_client_data"]["dynamic_variables"]
    assert variables["current_date"] == "December 6, 2026" and variables["timezone"] == "America/New_York"
    assert variables["preferred_window"] == slot["label"] == "Thursday, December 10 at 9:00 AM"
    api.finish({**APPROVED, "appointment_date": "2026-12-10"})
    assert tick(c)["state"] == "RESOLVED" and any("December 10" in m["content"] for m in saved(c))


def test_simulated_confirmation_moves_the_same_clock(c):
    task, _ = options(c)
    chosen = c.post(f"{B}/tasks/{task['id']}/request", headers=MAYA, json={"slot_id": "slot_rv_2"}).json()["task"]
    assert approve(c, chosen, None).json()["state"] == "REQUESTED"
    before = state(c)["clock"]
    done = c.post("/v1/demo/confirm", headers=MAYA, json={"client_action_id": "conf", "profile_id": "raj", "task_id": task["id"]})
    assert done.json()["state"] == "RESOLVED"
    assert state(c)["clock"] == datetime.fromisoformat(before).replace(minute=1).isoformat()


def test_legacy_demo_store_keeps_its_history_and_frozen_clock_until_reset(tmp_path, fixed_clock):
    path = tmp_path / "old.db"
    with TestClient(create_app(path, MockModel(), demo=True, interval=3600)):  # Seeded on the old fixed date.
        pass
    with connect(path) as db:
        db.execute("UPDATE settings SET anchor=NULL, set_at=NULL")
        db.execute("INSERT INTO messages (id, profile_id, role, content, created_at) VALUES ('msg_old', 'raj', 'user', 'kept', '2026-04-13T21:00:00+00:00')")
    fixed_clock.at = datetime.fromisoformat(TODAY)
    with TestClient(create_app(path, MockModel(), demo=True, interval=3600)) as c:
        fixed_clock.advance(hours=1)
        assert state(c)["clock"] == state(c)["anchor"] == "2026-04-13T21:00:00+00:00"
        assert "kept" in [m["content"] for m in c.get(B + "/messages", headers=MAYA).json()]
        assert c.post("/v1/demo/advance", headers=MAYA, json={}).json()["clock"] == "2026-04-14T12:00:00+00:00"
        assert c.get(B + "/tasks", headers=MAYA).json()[0]["due_date"] == "2026-04-28"
        assert c.post("/v1/demo/sync", headers=MAYA).json()["created"] == []
        c.post("/v1/demo/reset", headers=MAYA, json={}).raise_for_status()
        assert state(c)["clock"] == state(c)["anchor"] == "2026-12-05T15:30:00+00:00"


def test_repeated_pollen_injection_within_a_minute_is_a_replay(c, today):
    first = c.post("/v1/demo/environment/raj", headers=MAYA)
    today.advance(seconds=20)
    again = c.post("/v1/demo/environment/raj", headers=MAYA)
    assert first.json()["created"] and again.status_code == 200 and not again.json()["created"]
    assert again.json()["event_id"] == first.json()["event_id"]


@pytest.mark.parametrize("before, status", [(30, "RESOLVED"), (0, 409)])
def test_simulated_confirmation_in_the_final_minute_before_the_visit(c, today, before, status):
    task, found = options(c)
    slot = next(o for o in found if o["slot_id"] == "slot_rv_2")
    chosen = c.post(f"{B}/tasks/{task['id']}/request", headers=MAYA, json={"slot_id": "slot_rv_2"}).json()["task"]
    approve(c, chosen, None).raise_for_status()
    today.at = datetime.fromisoformat(slot["starts_at"]) - (datetime.fromisoformat(state(c)["clock"]) - today.at)
    today.advance(seconds=-before)
    done = c.post("/v1/demo/confirm", headers=MAYA, json={"client_action_id": "conf", "profile_id": "raj", "task_id": task["id"]})
    assert (done.json()["state"] if status == "RESOLVED" else done.status_code) == status
