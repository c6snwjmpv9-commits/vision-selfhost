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
        assert {d.account_id for d in db.scalars(select(Draft))} == {"a", "b"}
