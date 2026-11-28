from datetime import datetime
from backend.scheduler import ZONE, tick, quiet
from backend.db import Notification, Account
from sqlalchemy import select


def test_brief_restart_dst(sessions, monkeypatch):
    monkeypatch.setenv("DIGEST_ENABLED", "true")
    for day in (24, 25, 26):
        now = datetime(2026, 10, day, 8, 0, tzinfo=ZONE)
        tick(sessions, now)
        tick(sessions, now)
    with sessions() as db:
        assert len(db.scalars(select(Notification)).all()) == 3
    assert quiet(datetime(2026, 10, 25, 2, 30, tzinfo=ZONE, fold=1), "22:00-07:00")


def test_failure(sessions):
    with sessions.begin() as db:
        a = db.get(Account, "u")
        a.provider = "isis"
        a.settings = {"read_enabled": True}
    tick(sessions)
    with sessions() as db:
        assert db.get(Account, "u").settings["failures"] == 1
