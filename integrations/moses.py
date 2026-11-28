"""Derive the EES report date from a personal lab and the course announcement."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from backend.db import Notification, Task, key
from backend.queue import record


def report_due(db, source, start, confirmed):
    previous = db.get(Task, key(source.id, "tasks", "ees-report"))
    title = source.meta["title"]
    lab = re.search(r"\bEES\b|elektrische\w* energiesystem", title, re.I) and re.search(r"\blabor|\bpraktikum|\bversuch", title, re.I)
    if not confirmed or not start or not lab:
        if previous and previous.status == "open":
            previous.status = "withdrawn"
        return
    rule = db.scalar(select(Notification).where(
        Notification.payload["title"].as_string() == "EES · Protokollabgabe zwei Wochen nach dem jeweiligen Labortermin",
        Notification.status == "delivered",
    ).limit(1))
    if not rule:
        return
    if len(start) == 10:
        day = date.fromisoformat(start)
    else:
        instant = datetime.fromisoformat(start)
        day = (instant.astimezone(ZoneInfo("Europe/Berlin")) if instant.tzinfo else instant).date()
    record(db, Task, source, {
        "title": "Protokoll abgeben · " + title, "academic_kind": "report", "course": "EES",
        "due": (day + timedelta(days=14)).isoformat(), "priority": "normal",
        "evidence": rule.payload["title"], "rule_source_id": rule.source_id,
    }, previous.status if previous and previous.status in {"manual_done", "confirmed_done"} else "open", "ees-report")
