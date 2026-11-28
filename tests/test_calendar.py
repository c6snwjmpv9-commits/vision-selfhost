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
