from fastapi.testclient import TestClient
from sqlalchemy import select
from backend import api
from backend.db import Draft, Task
from backend.queue import capture, record
from backend.views import items


def test_reply_preview_and_idempotent_save(sessions, monkeypatch):
    with sessions.begin() as db:
        src = capture(db, "a", "chat", "1", "Wann passt dir die Montage?", 1, {"thread_title":"Kontakt"})
        task = record(db, Task, src, {"title":"Termin für die Montage mit Kontakt klären"}, "open")
        identity = task.id
    with sessions() as db:
        solution = items(db, Task)[0]["solution"]
        assert src.text in solution["prompt"]
        assert "Montage" in solution["reply"]
        assert db.scalar(select(Draft)) is None
    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE","bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN","x"*40)
    with TestClient(api.app) as c:
        path = f"/v1/tasks/{identity}/reply-draft"
        assert c.post(path).status_code in {401,403}
        c.headers["Authorization"] = "Bearer " + "x"*40
        first = c.post(path)
        assert first.status_code == 200
        assert c.post(path).json() == first.json()
    with sessions() as db:
        assert db.scalars(select(Draft)).one().payload["body"] == solution["reply"]
