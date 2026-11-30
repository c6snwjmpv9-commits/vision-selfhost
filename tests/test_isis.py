from backend.db import Account, Task, Event, Notification
from backend.queue import run_one
from integrations.isis import ingest, feed
from sqlalchemy import select
import pytest


def sample(day=4, seq=1):
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:sheet\r\nSEQUENCE:{seq}\r\nSUMMARY:Abgabe 6\r\nDTSTART:202612{day:02}T120000Z\r\nEND:VEVENT\r\nEND:VCALENDAR".encode()


def test_extension_and_missing(sessions):
    for raw in (
        sample(),
        sample(),
        sample(8, 2),
        sample(4, 1),
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR",
    ):
        with sessions.begin() as db:
            ingest(db, db.get(Account, "u"), raw)
        while run_one(sessions):
            pass
    with sessions() as db:
        t = db.scalars(select(Task)).one()
        assert t.payload["due"].startswith("2026-12-08")
        assert db.scalars(select(Event)).one()
        assert len(db.scalars(select(Notification)).all()) == 1


def test_feed_rejects_unconfigured_origin():
    with pytest.raises(ValueError):
        feed("https://example.invalid/")


def test_weekly_series_and_coverage(sessions):
    from datetime import datetime
    from backend.views import items

    raw = sample().replace(b"END:VEVENT", b"RRULE:FREQ=WEEKLY;COUNT=3\r\nEND:VEVENT")
    with sessions.begin() as db:
        assert (
            ingest(
                db,
                db.get(Account, "u"),
                raw,
                datetime.fromisoformat("2026-12-01T12:00+01:00"),
            )
            == 3
        )
    while run_one(sessions):
        pass
    with sessions.begin() as db:
        assert len(items(db, Task)) == 3
        ingest(
            db, db.get(Account, "u"), b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR"
        )
        db.flush()
        assert all(t["coverage_uncertain"] for t in items(db, Task))


def test_paired_mail_before_feed(sessions):
    from backend.queue import capture
    from backend.views import items

    url = "https://isis.tu-berlin.de/mod/assign/view.php?id=12"
    with sessions.begin() as db:
        mail = db.get(Account, "a")
        mail.context = "university"
        mail.settings = {"isis_account": "u"}
        db.get(Account, "u").provider = "isis"
        capture(db, "a", "mail", "m", "Abgabe 04.12.2026 um 13:00 Uhr\n" + url, 0)
    run_one(sessions)
    with sessions.begin() as db:
        ingest(
            db,
            db.get(Account, "u"),
            sample().replace(b"END:VEVENT", ("URL:" + url + "\r\nEND:VEVENT").encode()),
        )
    run_one(sessions)
    with sessions() as db:
        assert len(items(db, Task)) == 1
        assert items(db, Task)[0]["account_id"] == "u"


@pytest.mark.parametrize(
    "title,kind,has_due",
    [
        ("Hausaufgabe 4 fällig", "homework", True),
        ("Ausgabe Übungsblatt 4", "homework", False),
        ("Protokoll-Abgabe Versuch 2", "report", True),
        ("Anmeldeschluss: Anmeldung zur Klausur", "exam_registration", True),
        ("Prüfungsanmeldung beginnt", "exam_registration", False),
        ("Klausur Elektrotechnik", None, False),
    ],
)
def test_academic_obligations(sessions, title, kind, has_due):
    with sessions.begin() as db:
        ingest(db, db.get(Account, "u"), sample().replace(b"Abgabe 6", title.encode()))
    run_one(sessions)
    with sessions() as db:
        task = db.scalar(select(Task))
        if kind:
            assert task.payload["academic_kind"] == kind
            assert bool(task.payload["due"]) == has_due
        else:
            assert task is None
        assert (
            bool(
                db.scalar(
                    select(Notification).where(Notification.status == "scheduled")
                )
            )
            == has_due
        )


def test_withdrawn_deadline_and_reinstatement(sessions):
    from backend.views import items
    for title, extra, visible in [
        ("Hausaufgabe fällig", "", True),
        ("Hausaufgabe fällig", "STATUS:CANCELLED\r\n", False),
        ("Hausaufgabe fällig", "", True),
        ("Kursbesprechung", "STATUS:CONFIRMED\r\n", False),
    ]:
        raw = sample().replace(b"Abgabe 6",title.encode()).replace(b"END:VEVENT", extra.encode()+b"END:VEVENT")
        with sessions.begin() as db:
            ingest(db, db.get(Account,"u"), raw)
        while run_one(sessions):
            pass
        with sessions() as db:
            assert bool(items(db,Task)) == visible
            assert bool(db.scalar(select(Notification).where(Notification.status=="scheduled"))) == visible


def test_old_isis_tasks_do_not_displace_current_tasks(sessions):
    from datetime import date, timedelta
    from backend import views
    from backend.db import Account, Source, Task

    today = date.today()
    with sessions.begin() as db:
        db.get(Account, "u").provider = "isis"
        for i, days in enumerate((-400, -300, 1)):
            stamp = (today + timedelta(days=days)).isoformat()
            src = Source(id=str(i), account_id="u", source_type="ics", provider_item_id=str(i),
                         text="Hausaufgabe", received_at=0, content_hash=str(i), meta={"start": stamp})
            db.add(src)
            db.flush()
            db.add(Task(id=str(i), account_id="u", source_id=src.id,
                        payload={"title":"Hausaufgabe", "due":stamp if i == 1 else None}))
        db.flush()
        assert [row["id"] for row in views.items(db, Task, limit=1)] == ["2"]


def test_lecture_filter_hides_lectures_and_preserves_deadlines(sessions):
    from backend import views
    for title, seq in [("Hausaufgabe zur Vorlesung: Abgabe", 1), ("Aufgaben zu VL 3 beginnt", 2)]:
        with sessions.begin() as db:
            ingest(db, db.get(Account, "u"), sample(seq=seq).replace(b"Abgabe 6", title.encode()))
        while run_one(sessions):
            pass
        with sessions() as db:
            assert bool(views.items(db, Event)) == (seq == 1)
            assert bool(views.items(db, Task)) == (seq == 1)
            assert db.scalar(select(Event))


def test_old_semester_decisions_do_not_hide_current_whatsapp(sessions, monkeypatch):
    from datetime import datetime
    from backend import views
    from backend.db import Approval
    from backend.queue import capture, record

    class SemesterClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 28, 12, tzinfo=tz)

    monkeypatch.setattr(views, "datetime", SemesterClock)
    with sessions.begin() as db:
        for account_id, kind, title, received, start in [
            ("u", "isis", "Alter ISIS-Termin", "2026-11-28", "2025-12-20"),
            ("u", "mail", "Alte Uni-Rückfrage", "2026-08-20", None),
            ("u", "mail", "Neue Uni-Rückfrage", "2026-11-26", None),
            ("a", "voice", "WhatsApp-Rückfrage", "2026-11-27", None),
        ]:
            source = capture(db, account_id, kind, title, title,
                             datetime.fromisoformat(received + "T12:00:00+01:00").timestamp(),
                             {"sender": "Kontakt"})
            record(db, Approval, source, {"title": title, "start": start}, "pending")
        db.flush()
        decisions = views.items(db, Approval)
        assert [decision["title"] for decision in decisions] == ["WhatsApp-Rückfrage", "Neue Uni-Rückfrage"]
        assert decisions[0]["origin"]["type"] == "voice"
        assert views.items(db, Approval, limit=1) == decisions[:1]


def test_feed_timestamp_keeps_shelved_decision(sessions):
    from backend.db import Approval
    raw = sample().replace(b"Abgabe 6", b"Kursbesprechung")
    for day in (1, 2):
        stamped = raw.replace(b"END:VEVENT", f"DTSTAMP:2026120{day}T120000Z\r\nEND:VEVENT".encode())
        with sessions.begin() as db:
            ingest(db, db.get(Account, "u"), stamped)
        while run_one(sessions):
            pass
        with sessions.begin() as db:
            a = db.scalar(select(Approval))
            if day == 1:
                a.status = "deferred"
            else:
                assert a.status == "deferred"


def test_semester_pause_by_ics_category(sessions):
    from datetime import datetime
    from backend import views
    raw = sample().replace(b"END:VEVENT", b"CATEGORIES:[WiSe 2026/27] TEST-VL\r\nEND:VEVENT")
    for month, visible in [(10, True), (11, False), (12, True)]:
        with sessions.begin() as db:
            account = db.get(Account, "u")
            account.settings = {"course_pause": {"terms": ["TEST"], "from": "2026-11-01", "until": "2026-12-01"}}
            ingest(db, account, raw, datetime(2026, month, 1))
        while run_one(sessions):
            pass
        with sessions() as db:
            assert bool(views.items(db, Event)) == visible


def test_expired_and_same_day_deadlines(sessions):
    from backend.views import items
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = datetime(2026, 11, 30, 12, tzinfo=ZoneInfo("Europe/Berlin"))
    with sessions.begin() as db:
        for n, value in enumerate(["2025-11-30", "2026-11-15", "2026-11-30T09:00+01:00", "2026-11-30", "2026-11-30T14:00+01:00"]):
            db.add(Task(id=str(n), account_id="u", status="open", payload={"due":value}))
        db.flush()
        assert {r["id"] for r in items(db, Task, now=now)} == {"3", "4"}
