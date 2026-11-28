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
