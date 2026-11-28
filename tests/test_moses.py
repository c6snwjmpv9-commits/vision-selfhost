from sqlalchemy import select
from backend.db import Account, Notification, Task
from backend.queue import run_one
from integrations.isis import ingest


def test_moses_personal_lab_with_verified_report_rule(sessions):
    data = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:lab\r\nSUMMARY:EES Labor 3\r\nDTSTART:20261204T230000Z\r\nSTATUS:CONFIRMED\r\nEND:VEVENT\r\nEND:VCALENDAR"
    with sessions.begin() as db:
        account = Account(id="moses", provider="moses", context="university",settings={})
        db.add(account)
        db.add(Notification(id="rule", account_id="u", status="delivered",payload={"title":"EES · Protokollabgabe zwei Wochen nach dem jeweiligen Labortermin"}))
        assert ingest(db, account, data) == 1
    while run_one(sessions):
        pass
    with sessions.begin() as db:
        assert db.scalars(select(Task)).one().payload["due"] == "2026-12-19"
        ingest(db, db.get(Account, "moses"), data.replace(b"CONFIRMED", b"CANCELLED"))
    while run_one(sessions):
        pass
    with sessions() as db:
        assert db.scalars(select(Task)).one().status == "withdrawn"
