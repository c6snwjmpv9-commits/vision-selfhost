import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.db import Base, Account


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "test.db"))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions.begin() as db:
        db.add_all(
            [
                Account(id=a, provider="fake", context=c)
                for a, c in [("a", "private"), ("b", "business"), ("u", "university")]
            ]
        )
    yield sessions
    engine.dispose()
