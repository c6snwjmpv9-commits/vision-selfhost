"""Initialize an independent installation, without demo or provider data."""
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from .db import Account, Session


def main():
    command.upgrade(Config("alembic.ini"), "head")
    with Session.begin() as db:
        for name, context in (("Privat", "private"), ("Universität", "university"), ("Geschäftlich", "business")):
            exists = db.scalar(select(Account.id).where(Account.context == context, Account.provider == "local").limit(1))
            if not exists and not db.get(Account, name):
                db.add(Account(id=name, context=context, provider="local", settings={}))


if __name__ == "__main__":
    main()
