from backend.queue import capture, run_one
from backend.db import Account, Event, Approval
from integrations.calendar import reconcile
from sqlalchemy import select
from types import SimpleNamespace
from copy import deepcopy


class FakeAPI:
    def __init__(self):
        self.events = {}
        self.writes = 0

    def lookup(self, identity):
        return self.events.get(identity)

    def busy(self, *args):
        return False

    def matches(self, uid):
        return []

    def write(self, identity, body, etag):
        self.writes += 1
        row = {**deepcopy(body), "etag": str(self.writes), "id": identity}
        self.events[identity] = row
        return row


def test_reconcile_create_replay_move_edit_cancel(monkeypatch):
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("AUTO_CALENDAR_ENABLED", "true")
    a = SimpleNamespace(id="a", settings={"auto_calendar": True})
    e = SimpleNamespace(
        source_id="x",
        payload={
            "title": "Test",
            "status": "confirmed",
            "start": "2026-12-01T09:00+01:00",
            "end": "2026-12-01T09:45+01:00",
        },
    )
    provider = FakeAPI()
    assert reconcile(provider, e, a) == "applied"
    assert reconcile(provider, e, a) == "linked"
    e.payload.update(start="2026-12-02T09:00+01:00", end="2026-12-02T09:45+01:00")
    assert reconcile(provider, e, a) == "applied"
    stored = next(iter(provider.events.values()))
    stored.update(summary="Manuell geändert", etag="manual")
    assert reconcile(provider, e, a) == "review"
    e.payload["status"] = "cancelled"
    assert reconcile(provider, e, a) == "review"
    assert provider.writes == 2


def test_approved_mail_format(sessions):
    with sessions.begin() as db:
        a = db.get(Account, "a")
        a.settings = {"trusted_event_label": "approved"}
        capture(
            db,
            "a",
            "mail",
            "1",
            "Termin bestätigt: Seminar\nBeginn: 2026-12-04T11:00+01:00\nEnde: 2026-12-04T12:00+01:00",
            1,
            {"provider_labels": ["approved"]},
        )
    run_one(sessions)
    with sessions() as db:
        assert db.scalars(select(Event)).one().payload["title"] == "Seminar"
        assert not db.scalar(select(Approval))


def test_new_revision_stops_pending_write(sessions):
    with sessions.begin() as db:
        s = capture(db, "a", "mail", "x", "Termin bestätigt", 1)
        db.add(
            Event(
                id="pending",
                account_id="a",
                source_id=s.id,
                status="candidate",
                payload={},
            )
        )
    with sessions.begin() as db:
        capture(db, "a", "mail", "x", "Termin abgesagt", 2)
        assert db.get(Event, "pending").status == "review"
