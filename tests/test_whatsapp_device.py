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
    info = SimpleNamespace(ID="delivery", Timestamp=1, Pushname="Kontakt",
                           MessageSource=SimpleNamespace(Chat=jid, Sender=jid, IsFromMe=False, IsGroup=False))
    message = SimpleNamespace(conversation="Ich komme morgen zu dir.", HasField=lambda _: False)
    event = SimpleNamespace(Info=info, Message=message, IsViewOnce=False, IsViewOnceV2=False,
                            IsViewOnceV2Extension=False, IsEphemeral=False)
    assert whatsapp_server.ingest(None, event)
    assert whatsapp_server.ingest(None, event)
    with sessions() as db:
        source = db.scalars(select(Source)).one()
        assert source.meta["thread_title"] == "Kontakt"
        assert source.meta["direction"] == "incoming"
