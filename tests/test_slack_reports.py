from sqlalchemy import select
from backend.db import Account, Notification, Source
from integrations.slack_reports import ingest

def test_only_selected_bot_and_idempotent_report(sessions):
    with sessions.begin() as db:
        account = db.get(Account, "b")
        account.settings = {"workspace":"unit","channel":"C123","bot_id":"B123"}
        msg = {"bot_id":"B123","ts":"1795536764.899149","text":"Tagesstatus"}
        ingest(db, account, {**msg,"bot_id":"B000"})
        assert not db.scalar(select(Source))
        ingest(db, account, msg)
        ingest(db, account, msg)
        assert db.scalars(select(Notification)).one().payload["source_url"].startswith("https://unit.slack.com/archives/C123/")
