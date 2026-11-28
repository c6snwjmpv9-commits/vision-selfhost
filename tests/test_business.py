from backend.db import Case, Draft
from backend.queue import capture, run_one
from sqlalchemy import select


def test_account_thread_boundaries(sessions):
    with sessions.begin() as db:
        for account in ("a", "b"):
            capture(
                db,
                account,
                "mail",
                "same",
                "Kontaktformular funktioniert nicht.\nWann?",
                1,
                {"thread": "same", "sender": "demo@example.invalid"},
            )
    while run_one(sessions):
        pass
    with sessions() as db:
        assert db.scalars(select(Case)).one().account_id == "b"
        assert {d.account_id for d in db.scalars(select(Draft))} == {"b"}


def test_legacy_placeholder_draft_is_hidden(sessions):
    from backend.views import items

    with sessions.begin() as db:
        db.add(Draft(id="old", account_id="a", payload={"body": "[BITTE ERGÄNZEN]\n\nSignatur"}, status="local"))
        db.add(Draft(id="ready", account_id="a", payload={"body": "Welche Fehlermeldung erscheint?"}, status="local"))
        db.flush()
        assert [row["id"] for row in items(db, Draft)] == ["ready"]


def test_draft_can_be_edited_and_archived(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import api

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    with sessions.begin() as db:
        db.add(Draft(id="one", account_id="a", payload={"body": "Erster Text"}, status="local"))
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as client:
        path = "/v1/drafts/one"
        client.patch(path, json={"body": "Mein Antworttext"}).raise_for_status()
        assert client.get("/v1/drafts").json()[0]["body"] == "Mein Antworttext"
        client.post(path + "/archive").raise_for_status()
        assert client.get("/v1/drafts").json() == []
