from types import SimpleNamespace as NS
import pytest
from integrations.calendar import canonical, reconcile


class Free:
    def lookup(self, i):
        return None

    def busy(self, a, b):
        return False

    def matches(self, uid):
        return []


def test_default_dry_run():
    event = NS(
        payload={
            "title": "Demo",
            "status": "confirmed",
            "start": "2026-12-01T12:00+01:00",
            "end": "2026-12-01T13:00+01:00",
        },
        source_id="x",
    )
    assert reconcile(Free(), event, NS(id="a", settings={})) == "dry-run"
    event.payload["status"] = "cancelled"
    assert reconcile(Free(), event, NS(id="a", settings={})) == "review"


def test_dst():
    assert canonical("2026-10-25T02:30+01:00") != canonical("2026-10-25T02:30+02:00")
    with pytest.raises(ValueError):
        canonical("2026-10-25T02:30")


def test_agenda_contains_confirmed_entries_only(sessions, monkeypatch):
    from backend import api
    from backend.db import Event
    from fastapi.testclient import TestClient

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        for i, (state, confirmation) in enumerate(
            [
                ("provider", "confirmed"),
                ("provider", "tentative"),
                ("provider", None),
                ("review", "confirmed"),
                ("cancelled", "confirmed"),
                ("simulated", "unknown"),
            ]
        ):
            db.add(
                Event(
                    id=str(i),
                    account_id="a",
                    status=state,
                    payload={
                        "title": str(i),
                        "start": "2026-12-06",
                        "status": confirmation,
                    },
                )
            )
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as c:
        assert [e["title"] for e in c.get("/v1/agenda").json()] == ["0"]


def test_calendar_entry_edit_survives_source_refresh(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api
    from backend.db import Event
    from backend.queue import capture, record

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    original = {"title": "Importiert", "start": "2026-12-01", "status": "confirmed"}
    with sessions.begin() as db:
        source = capture(db, "u", "isis", "e1", "Importiert", 1)
        source_id = source.id
        entry_id = record(db, Event, source, original, "simulated").id

    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as client:
        path = "/v1/agenda/" + entry_id
        edit = {"title": "Neuer Titel", "start": "2026-12-02", "end": "2026-12-04"}
        assert client.patch(path, json={**edit, "end": edit["start"]}).status_code == 422
        assert client.patch(path, json=edit).is_success
        with sessions.begin() as db:
            from backend.db import Source
            row = record(db, Event, db.get(Source, source_id), original, "simulated")
            assert row.payload["title"] == "Importiert"
        [shown] = client.get("/v1/agenda").json()
        assert {key: shown[key] for key in edit} == edit
        assert shown["all_day"]
        assert "_calendar_edit" not in shown


def test_own_appointment_can_be_entered_without_dictation(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api
    from backend.db import Account

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        db.add(Account(id="Privat", provider="local", context="private"))
    entry = {"title": "Treffen", "start": "2026-11-29T11:00:00+01:00", "delivery_id": "calendar-test"}
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as client:
        result = client.post("/v1/agenda", json=entry)
        assert result.status_code == 201
        assert client.post("/v1/agenda", json=entry).json() == result.json()
        [saved] = client.get("/v1/agenda").json()
        assert saved["title"] == "Treffen"
        assert saved["start"] == entry["start"]
        assert saved["confirmation"] == "confirmed"
