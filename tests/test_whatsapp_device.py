from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import whatsapp_link
from backend.db import Source
from integrations import whatsapp_server
from sqlalchemy import select


def test_pairing_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("VISION_WHATSAPP_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(whatsapp_link.routes(lambda: None))
    with TestClient(app) as client:
        path = "/v1/whatsapp-device"
        assert client.get(path).json()["state"] == "off"
        assert client.post(path, json={}).status_code == 503
        whatsapp_link.write(tmp_path / "heartbeat", {"at": whatsapp_link.time.time()})
        assert client.post(path, json={"phone": "xx"}).status_code == 422
        assert client.post(path, json={}).status_code == 200
        assert client.post(path, json={}).status_code == 409
        folder = tmp_path / whatsapp_link.current()
        whatsapp_link.write(folder / "status", {"state":"pair","code":"expired","expires":0})
        assert client.get(path).json() == {"state":"expired"}
        assert client.delete(path).json()["state"] == "off"


def test_device_event(sessions, monkeypatch):
    from backend import db as storage
    monkeypatch.setattr(storage, "Session", sessions)
    monkeypatch.setenv("VISION_DEVICE_ID", "test")
    monkeypatch.setattr(whatsapp_server, "current", lambda: "test")
    with sessions.begin() as db:
        db.add(storage.Account(id="Privat", provider="local", context="private", settings={}))
    jid = SimpleNamespace(Server="s.whatsapp.net", User="contact")
    info = SimpleNamespace(ID="delivery", Timestamp=1795872181000, Pushname="Kontakt",
                           MessageSource=SimpleNamespace(Chat=jid, Sender=jid, IsFromMe=False, IsGroup=False))
    message = SimpleNamespace(conversation="Ich komme morgen zu dir.", HasField=lambda _: False)
    event = SimpleNamespace(Info=info, Message=message, IsViewOnce=False, IsViewOnceV2=False,
                            IsViewOnceV2Extension=False, IsEphemeral=False)
    alias = SimpleNamespace(Server="lid", User="alias")
    archived_ids = {"alias"}
    client = SimpleNamespace(
        chat_settings=SimpleNamespace(get_chat_settings=lambda j: SimpleNamespace(Archived=j.User in archived_ids)),
        get_lid_from_pn=lambda _: alias,
    )
    assert not whatsapp_server.ingest(client, event)
    with sessions() as db:
        assert db.scalar(select(Source)) is None
    archived_ids.clear()
    assert whatsapp_server.ingest(client, event)
    assert whatsapp_server.ingest(client, event)
    with sessions() as db:
        source = db.scalars(select(Source)).one()
        assert source.received_at == 1795872181
        assert source.meta["thread_title"] == "Kontakt"
        assert source.meta["direction"] == "incoming"


def test_whatsapp_appointment_requires_complete_times(sessions, monkeypatch):
    from datetime import datetime
    from backend import api
    from backend.db import Approval
    from backend.queue import capture, record

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        received = datetime.fromisoformat("2026-11-27T12:00:00+01:00").timestamp()
        source = capture(db, "a", "chat", "test", "Treffen morgen von 14 bis 15 Uhr?", received)
        approval = record(db, Approval, source, {"kind": "event", "title": "Treffen"}, "pending")
        path = "/v1/approvals/" + approval.id
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as client:
        [proposal] = client.get("/v1/approvals").json()
        assert proposal["appointment"] == {
            "start": "2026-11-28T14:00:00+01:00",
            "end": "2026-11-28T15:00:00+01:00",
            "estimated_end": False,
            "title": "Treffen",
        }
        token = client.post(path + "/challenge").json()["token"]
        assert client.post(path + "/confirm", json={"token": token}).status_code == 422
        times = {"title": "Treffen", "start": "2030-06-01T14:00+02:00", "end": "2030-06-01T15:00+02:00"}
        client.post(path + "/correct", json=times).raise_for_status()
        token = client.post(path + "/challenge").json()["token"]
        client.post(path + "/confirm", json={"token": token}).raise_for_status()
        assert any(event["title"] == "Treffen" for event in client.get("/v1/agenda").json())


def test_chat_invitation_uses_activity_and_contact_as_title(sessions):
    from datetime import datetime
    from backend.db import Approval, Event
    from backend.queue import capture, run_one
    from backend.views import items

    received = datetime.fromisoformat("2026-11-28T11:00:00+01:00").timestamp()
    with sessions.begin() as db:
        capture(db, "a", "chat", "bib", "Lass dann morgen 11Uhr Bib treffen!",
                received, {"thread_title": "Alex", "direction": "incoming"})
    assert run_one(sessions)
    with sessions() as db:
        [proposal] = items(db, Approval)
        assert proposal["appointment"]["title"] == "Treffen in der Bibliothek mit Alex"
        assert proposal["appointment"]["start"] == "2026-11-29T11:00:00+01:00"
        assert not db.scalar(select(Event))


def test_mac_poll_skips_archived_and_drops_voice_retry(sessions, tmp_path, monkeypatch):
    import sqlite3
    from integrations import whatsapp_local as wa
    from backend import db as storage

    monkeypatch.setattr(wa, "Session", sessions)
    monkeypatch.setattr(wa.speech, "transcribe", lambda _: (_ for _ in ()).throw(AssertionError("archived voice")))
    stamp = storage.utc() - wa.APPLE_EPOCH
    with sqlite3.connect(tmp_path / "ChatStorage.sqlite") as client:
        client.executescript("""
            CREATE TABLE zwachatsession(z_pk PRIMARY KEY, zpartnername, zsessiontype, zarchived);
            CREATE TABLE zwamediaitem(z_pk PRIMARY KEY, zmedialocalpath);
            CREATE TABLE zwamessage(z_pk INTEGER PRIMARY KEY, zstanzaid, zmessagedate,
                zisfromme, zmessagetype, ztext, zchatsession, zpushname, zmediaitem);
            INSERT INTO zwachatsession VALUES(1,'Gruppe',1,1),(2,'Kontakt',0,0);
        """)
        client.executemany("INSERT INTO zwamessage VALUES(?,?,?,0,?,'Termin morgen',?,NULL,NULL)",
                           [(1,"active",stamp,0,2),(2,"archived",stamp,0,1),(3,"voice",stamp,3,1)])
    identity = storage.key("Privat", "whatsapp-local")
    with sessions.begin() as db:
        db.add(storage.Account(id="Privat", provider="local", context="private", settings={}))
        db.flush()
        db.add(storage.Cursor(id=identity, account_id="Privat", status="whatsapp-local",
                              payload={"audio_pending": {"3": 0}}))
    wa.poll(tmp_path)
    with sessions() as db:
        assert db.get(storage.Cursor, identity).payload["audio_pending"] == {}
        assert db.get(storage.Cursor, identity).payload["last"] == 3
        assert len(db.scalars(select(Source)).all()) == 1
    with sqlite3.connect(tmp_path / "ChatStorage.sqlite") as client:
        client.execute("UPDATE zwachatsession SET zarchived=0")
    wa.poll(tmp_path)
    with sessions() as db:
        assert len(db.scalars(select(Source)).all()) == 1
