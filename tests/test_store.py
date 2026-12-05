from app.access import MEMBERS
import pytest
from fastapi import HTTPException

from app.fixtures import fixture, seed
from app.store import connect, initialize, insert_event, rows


def test_seed_and_immutable_replay(tmp_path):
    path = tmp_path / "demo.sqlite3"
    initialize(path)
    with connect(path) as db:
        seed(db)
        assert len(rows(db, "SELECT * FROM profiles")) == len(MEMBERS)
        assert not rows(db, "SELECT * FROM insights")
        event = fixture("daniel", "abc", "ehr", "Clinic C", "clinical_fact", "2026-04-12T12:00:00Z", "Synthetic record")
        source, created = insert_event(db, event)
        assert created
        assert insert_event(db, event) == (source, False)
        event.payload.text = "Incompatible replay"
        with pytest.raises(HTTPException) as error:
            insert_event(db, event)
        assert error.value.status_code == 409
    with connect(path) as db:
        assert len(rows(db, "SELECT * FROM sources WHERE profile_id='daniel'")) == 3


def test_store_without_household_members_keeps_history(tmp_path):
    from app.model import MockModel
    from app.service import Service
    path = tmp_path / "old.sqlite3"
    Service(path, MockModel())
    with connect(path) as db:
        for table in ("messages", "memory", "sources"):
            db.execute(f"DELETE FROM {table} WHERE profile_id IN ('emma','ruth')")
        db.execute("DELETE FROM profiles WHERE id IN ('emma','ruth')")
        db.execute("UPDATE settings SET clock='2026-04-14T12:30:00+00:00'")
        insert_event(db, fixture("sarah", "kept", "ehr", "Clinic", "clinical_fact", "2026-04-12T12:00:00Z", "Kept record"))
    Service(path, MockModel())
    with connect(path) as db:
        assert {r["id"] for r in rows(db, "SELECT id FROM profiles")} == set(MEMBERS)
        assert rows(db, "SELECT * FROM sources WHERE external_id='kept'")
        assert rows(db, "SELECT * FROM sources WHERE id='wear_d_sleep'")
        assert rows(db, "SELECT clock FROM settings")[0]["clock"] == "2026-04-14T12:30:00+00:00"
