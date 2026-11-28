"""Trusted mail metadata carries calendar attachments, never tool instructions."""

from datetime import date, datetime
from icalendar import Calendar
from backend.db import Approval
from backend.queue import record


def materialize(db, source):
    attachments = source.meta.get("ics", [])
    out = []
    for raw in attachments:
        if not isinstance(raw, str) or len(raw.encode()) > 1_000_000:
            continue
        try:
            cal = Calendar.from_ical(raw)
        except (ValueError, TypeError):
            continue
        method = str(cal.get("METHOD", "")).upper()
        for event in cal.walk("VEVENT")[:50]:
            title = str(event.get("SUMMARY", "")).strip()
            uid = str(event.get("UID", "")).strip()
            if not title or not uid:
                continue
            start = getattr(event.get("DTSTART"), "dt", None)
            end = getattr(event.get("DTEND"), "dt", None)
            status = (
                "cancelled"
                if method == "CANCEL" or str(event.get("STATUS")) == "CANCELLED"
                else "proposed"
            )
            recurrence = bool(event.get("RRULE") or event.get("RECURRENCE-ID"))
            evidence = "SUMMARY:" + title
            data = {
                "kind": "event",
                "title": title,
                "location": str(event.get("LOCATION", "")).strip() or None,
                "uid": uid,
                "status": status,
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
                "all_day": isinstance(start, date) and not isinstance(start, datetime),
                "recurrence": recurrence,
                "evidence": evidence,
                "sequence": int(event.get("SEQUENCE", 0)),
                "source_url": source.meta.get("source_url"),
            }
            approval = record(db, Approval, source, data, "pending", "ics-" + uid)
            out.append(approval)
    return out
