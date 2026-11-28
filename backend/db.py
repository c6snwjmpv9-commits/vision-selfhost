"""Single-user storage. Every derived record carries its source account."""

import os
from datetime import datetime, timezone
from hashlib import sha256
import json
from sqlalchemy import JSON, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def utc():
    return datetime.now(timezone.utc).timestamp()


def key(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    context: Mapped[str]
    provider: Mapped[str]
    settings: Mapped[dict] = mapped_column(JSON, default=dict)


class Source(Base):
    __tablename__ = "source_items"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    source_type: Mapped[str]
    provider_item_id: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    received_at: Mapped[float]
    content_hash: Mapped[str]
    meta: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(default="RECEIVED")


class Record:
    id: Mapped[str] = mapped_column(String, primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    source_id: Mapped[str | None] = mapped_column(ForeignKey("source_items.id"))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="open")


class Fact(Record, Base):
    __tablename__ = "facts"


class Event(Record, Base):
    __tablename__ = "event_links"


class Task(Record, Base):
    __tablename__ = "tasks"


class Case(Record, Base):
    __tablename__ = "cases"


class Draft(Record, Base):
    __tablename__ = "drafts"


class Approval(Record, Base):
    __tablename__ = "approvals"


class Notification(Record, Base):
    __tablename__ = "notifications"


class Cursor(Record, Base):
    __tablename__ = "sync_cursors"


class Secret(Record, Base):
    __tablename__ = "credentials"


class Job(Record, Base):
    __tablename__ = "jobs"
    attempts: Mapped[int] = mapped_column(default=0)
    available: Mapped[float] = mapped_column(default=utc)


class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[str]
    source_id: Mapped[str]
    action: Mapped[str]
    result: Mapped[str]
    at: Mapped[float] = mapped_column(default=utc)


def url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    if os.getenv("POSTGRES_PASSWORD"):
        from sqlalchemy.engine import URL

        return URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER", "assistant"),
            password=os.environ["POSTGRES_PASSWORD"],
            host="db",
            database="assistant",
        )
    return "sqlite:///assistant.db"


engine = create_engine(url(), hide_parameters=True)
Session = sessionmaker(engine, expire_on_commit=False)


class RememberedSession(Base):
    __tablename__ = "remembered_sessions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    expires: Mapped[float]
