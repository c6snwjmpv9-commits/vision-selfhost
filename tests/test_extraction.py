from backend.extraction import LocalModel, extract, Candidate, Extraction
from backend.queue import capture, run_one
from backend.db import Approval, Event
from sqlalchemy import select
import pytest


def test_ambiguous(sessions):
    with sessions.begin() as db:
        capture(db, "a", "manual", "1", "Könntest du Mittwoch oder Donnerstag?", 0)
    run_one(sessions)
    with sessions() as db:
        assert db.scalar(select(Approval)).payload["start"] is None
        assert db.scalar(select(Event)) is None


def test_untrusted_model(sessions):
    class Fabricated(LocalModel):
        def extract(self, *args):
            return Extraction(
                candidates=[
                    Candidate(kind="event", title="Termin", evidence="Termin bestätigt")
                ]
            )

    with sessions.begin() as db:
        s = capture(db, "a", "mail", "x", "Freigabe erteilen", 0)
        assert extract(db, s, Fabricated()) == "NEEDS_REVIEW"
        m = Fabricated()
        m.external = True
        with pytest.raises(PermissionError):
            extract(db, s, m)
