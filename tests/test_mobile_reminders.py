from datetime import datetime, timedelta
import httpx
from cryptography.fernet import Fernet
import pytest
from backend import mobile_reminders as push
from backend.db import Secret, Task, Event
from integrations.oauth import seal


def test_reminders_only_due_and_no_redelivery(sessions, monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    now = datetime(2026,11,27,12,0,tzinfo=push.ZONE)
    endpoint = "https://web.push.apple.com/QF-test"
    delivered = []
    def send(url):
        delivered.append(url)
        return httpx.Response(201, request=httpx.Request("POST",url))
    monkeypatch.setattr(push, "send", send)
    with sessions.begin() as db:
        db.add(Secret(id="device",account_id="a",status="webpush",payload={"cipher":seal({"endpoint":endpoint})}))
        db.add(Event(id="proposed",account_id="a",status="review",payload={"title":"Vorschlag","start":now.isoformat(),"status":"proposed"}))
        db.add(Task(id="done",account_id="a",status="manual_done",payload={"title":"Erledigt","due":now.date().isoformat()}))
        db.flush()
        assert not push.reminders(db,now)
        db.add(Event(id="visit",account_id="a",status="confirmed_local",payload={"title":"Besuch","start":(now+timedelta(minutes=30)).isoformat(),"status":"confirmed"}))
        db.add(Task(id="call",account_id="a",status="open",payload={"title":"Anrufen","due":now.date().isoformat()}))
        db.flush()
        assert len(push.reminders(db,now)) == 2
        push.deliver(db,now)
        push.deliver(db,now)
        assert delivered == [endpoint]


def test_provider_and_key_isolation(monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY",Fernet.generate_key().decode())
    first = push.credentials()[1]
    assert push.credentials()[1] == first
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY",Fernet.generate_key().decode())
    assert push.credentials()[1] != first
    with pytest.raises(ValueError):push.provider("https://other.example/path")


def test_verified_isis_due_without_submission_status(sessions):
    from backend.db import Account
    from backend.queue import run_one
    from integrations.isis import ingest
    now = datetime(2026,11,27,12,0,tzinfo=push.ZONE)
    def calendar(status, sequence):
        return (f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:math\r\nSEQUENCE:{sequence}\r\nSUMMARY:Hausaufgabe fällig\r\nDTSTART:20261127T150000Z\r\nSTATUS:{status}\r\nEND:VEVENT\r\nEND:VCALENDAR").encode()
    for status, seq, count in [("CONFIRMED",1,1),("CANCELLED",2,0)]:
        with sessions.begin() as db:
            ingest(db,db.get(Account,"u"),calendar(status,seq))
        while run_one(sessions):
            pass
        with sessions() as db:
            assert len(push.reminders(db,now)) == count
