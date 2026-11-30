from backend.db import Event, Job
from backend.queue import capture, run_one
from integrations.fakes import FakeMail
from sqlalchemy import select


def test_restart_duplicate(sessions):
    identity, title, meta = FakeMail.items[0]
    for _ in range(2):
        with sessions.begin() as db:
            capture(db, "a", "fixture", identity, title, 1, meta)
    assert run_one(sessions)
    assert not run_one(sessions)
    with sessions() as db:
        assert len(db.scalars(select(Event)).all()) == 1


def test_failure_recovers(sessions):
    with sessions.begin() as db:
        capture(db, "a", "manual", "x", "?", 1)

    def fail(*args):
        raise TimeoutError

    assert run_one(sessions, fail)
    with sessions.begin() as db:
        j = db.scalar(select(Job))
        assert j.status == "FAILED_RETRYABLE"
        j.available = 0
    assert run_one(sessions)


def test_deferred_decision_survives_retry_and_can_be_restored(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api
    from backend.db import Approval
    from backend.queue import record

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        src = capture(db, "a", "chat", "shelf", "Eine Entscheidung", 1796000000)
        payload = {"kind": "task", "title": "Entscheidung"}
        identity = record(db, Approval, src, payload, "pending").id
        source_id = src.id
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as c:
        path = "/v1/approvals/" + identity
        c.post(path + "/shelf", json={"deferred": True}).raise_for_status()
        with sessions.begin() as db:
            from backend.db import Source
            record(db, Approval, db.get(Source, source_id), payload, "pending")
        assert c.get("/v1/approvals").json() == []
        assert c.get("/v1/overview").json()["decisions"] == []
        assert c.get("/v1/approvals/deferred").json()[0]["id"] == identity
        assert c.post(path + "/challenge").status_code == 409
        c.post(path + "/shelf", json={"deferred": False}).raise_for_status()
        assert c.get("/v1/approvals").json()[0]["id"] == identity


def test_morning_preferences_apply_to_future_messages_without_hiding_deadlines(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api
    from backend.db import Approval, Task
    from backend.queue import record

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    def add(identity, model, payload, status):
        with sessions.begin() as db:
            source = capture(db, "a", "chat", identity, identity, 1796000000,
                             {"thread": "shared-thread", "thread_title": "Projektgruppe"})
            record(db, model, source, payload, status)
            return source.id
    source = add("first", Approval, {"title":"Erster Vorschlag"}, "pending")
    with TestClient(api.app, headers={"Authorization":"Bearer " + "t" * 40}) as c:
        pref = c.get("/v1/overview").json()["decisions"][0]["feedback"]
        c.put("/v1/briefing/muted/" + source).raise_for_status()
        add("second", Approval, {"title":"Zweiter Vorschlag"}, "pending")
        from datetime import date, timedelta
        add("deadline", Task, {"title":"Abgabe", "due":(date.today()+timedelta(days=2)).isoformat()}, "open")
        brief = c.get("/v1/overview").json()
        assert brief["decisions"] == []
        assert brief["tasks"][0]["title"] == "Abgabe"
        assert len(c.get("/v1/approvals").json()) == 2
        c.delete("/v1/briefing/muted/" + pref["id"]).raise_for_status()
        assert len(c.get("/v1/overview").json()["decisions"]) == 2


def test_whatsapp_inbox_only_returns_chat_sources_with_thread(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api
    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        for i, (kind, meta) in enumerate([("chat", {"thread":"abc"}), ("voice", {"thread":"abc"}),
                                          ("mail", {"thread":"other"}), ("voice", {})]):
            capture(db, "a", kind, str(i), "Beispiel", 1700000000 + i, meta)
    with TestClient(api.app) as c:
        assert c.get("/v1/whatsapp-inbox").status_code in (401, 403)
        items = c.get("/v1/whatsapp-inbox", headers={"Authorization":"Bearer " + "t"*40}).json()
        assert [row["kind"] for row in items] == ["voice", "chat"]
        assert all(row["thread_id"] == "abc" for row in items)


def test_missed_chat_appointment_and_separate_new_invitation(sessions):
    from datetime import datetime
    from backend.db import Approval
    from backend.views import items
    stamp = datetime.fromisoformat("2026-11-30T12:00+01:00").timestamp()
    missed = "Leider konnte ich am heutigen Labortermin nicht teilnehmen."
    with sessions.begin() as db:
        capture(db, "a", "chat", "missed", missed, stamp)
        capture(db, "a", "chat", "new", missed + " Treffen wir uns Mittwoch um 14 Uhr?", stamp)
    while run_one(sessions):
        pass
    with sessions() as db:
        [proposal] = items(db, Approval)
        assert proposal["origin"]["quote"] == "Treffen wir uns Mittwoch um 14 Uhr?"
        assert proposal["appointment"]["start"] == "2026-12-02T14:00:00+01:00"


def test_task_period_uses_berlin_calendar_days_and_deadline_time():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from backend.views import task_period
    now = datetime(2026, 11, 30, 12, tzinfo=ZoneInfo("Europe/Berlin"))
    assert [task_period(due, now) for due in [
        None, "2026-11-27", "2026-11-30", "2026-11-30T10:59:00Z",
        "2026-12-13", "2026-12-13T23:00:00Z", "2026-12-14",
    ]] == ["soon", "past", "soon", "past", "soon", "later", "later"]


def test_whatsapp_intake_needs_more_than_a_time_word():
    from integrations.whatsapp_local import ACTION
    assert not any(ACTION.search(t) for t in ("Guten Morgen!", "Das kommt heute an.", "Bis Freitag!"))
    assert all(ACTION.search(t) for t in ("Treffen morgen?", "Kannst du die Datei schicken?", "Ich bringe das Messgerät mit."))
