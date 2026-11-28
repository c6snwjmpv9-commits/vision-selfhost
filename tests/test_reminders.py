from datetime import datetime, timedelta
from sqlalchemy import select
from backend.db import Account, Notification, Task
from backend.queue import run_one
from backend.scheduler import tick
from integrations.isis import ingest
from tests.test_isis import sample


def test_overdue_reminders_coalesce_and_completion(sessions):
    with sessions.begin() as db:
        ingest(db, db.get(Account, "u"), sample())
    run_one(sessions)
    now = datetime.fromisoformat("2026-12-03T14:00+01:00")
    tick(sessions, now)
    tick(sessions, now)
    with sessions.begin() as db:
        assert (
            len(
                db.scalars(
                    select(Notification).where(Notification.status == "delivered")
                ).all()
            )
            == 1
        )
        assert len(db.scalars(select(Notification)).all()) == 1
        db.scalar(select(Task)).status = "manual_done"
    tick(sessions, now + timedelta(days=1))
    with sessions() as db:
        assert (
            len(
                db.scalars(
                    select(Notification).where(Notification.status == "delivered")
                ).all()
            )
            == 1
        )


def test_removed_feed_entry_pauses_and_reappearance_resumes(sessions):
    from backend.scheduler import deliver
    when = datetime.fromisoformat("2026-12-03T14:00+01:00")
    with sessions.begin() as db:
        ingest(db, db.get(Account, "u"), sample())
    run_one(sessions)
    with sessions.begin() as db:
        account = db.get(Account, "u")
        ingest(db, account, b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR")
        deliver(db, when)
        assert not db.scalar(select(Notification).where(Notification.status=="delivered"))
        ingest(db, account, sample())
        deliver(db, when)
        assert db.scalar(select(Notification).where(Notification.status=="delivered"))
