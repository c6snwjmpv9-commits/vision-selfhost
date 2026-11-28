"""Persisted calendar actions. Only structured authorized sources may write."""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .db import Account, Audit, Event, Source, key, utc
from integrations.calendar import GoogleCalendar, reconcile
from integrations.oauth import client


def enabled():
    return (
        os.getenv("DRY_RUN", "true").lower() == "false"
        and os.getenv("AUTO_CALENDAR_ENABLED") == "true"
    )


def apply_calendar(session):
    if not enabled():
        return
    with session.begin() as db:
        ids = list(
            db.scalars(select(Event.id).where(Event.status.in_(["candidate", "retry"])))
        )
    for identity in ids:
        with session.begin() as db:
            event = db.scalar(
                select(Event)
                .where(Event.id == identity, Event.status.in_(["candidate", "retry"]))
                .with_for_update(skip_locked=True)
            )
            if not event or event.payload.get("retry_at", 0) > utc():
                continue
            source = db.get(Source, event.source_id)
            account = db.get(Account, event.account_id)
            if (
                event.payload.get("user_approved")
                and event.payload.get("approved_revision") != source.revision
            ):
                event.status = "review"
                continue
            cfg = account.settings
            from .db import Cursor

            coverage = db.get(Cursor, key(account.id, "isis-coverage"))
            if coverage and source.id in coverage.payload.get("missing", []):
                event.status = "review"
                continue
            if not cfg.get("auto_calendar"):
                continue
            dest = db.get(Account, cfg.get("calendar_account", ""))
            calendar = cfg.get("calendar_id")
            if (
                (
                    event.payload.get("user_approved")
                    and (
                        event.payload.get("approved_calendar_account"),
                        event.payload.get("approved_calendar_id"),
                    )
                    != (cfg.get("calendar_account"), calendar)
                )
                or not dest
                or dest.provider != "google-calendar"
                or dest.context != account.context
                or not calendar
                or not dest.settings.get("read_enabled")
                or not cfg.get("calendar_data_approved")
            ):
                event.status = "review"
            elif not (
                source.source_type == "isis"
                or authorized_mail(account, source)
                or event.payload.get("user_approved")
            ):
                event.status = "review"
            else:
                try:
                    with client(db, dest) as connection:
                        event.status = reconcile(
                            GoogleCalendar(connection, calendar), event, account
                        )
                except Exception:
                    n = event.payload.get("attempts", 0) + 1
                    event.status = "retry" if n < 5 else "review"
                    event.payload = {
                        **event.payload,
                        "attempts": n,
                        "retry_at": utc() + min(3600, 2**n * 15),
                    }
            db.add(
                Audit(
                    account_id=account.id,
                    source_id=source.id,
                    action="calendar_reconcile",
                    result=event.status,
                )
            )


def read_calendar(db, account):
    """Bounded owner-selected calendar snapshot. Manual entries are read-only."""
    from integrations.calendar import BASE
    from urllib.parse import quote

    calendar = account.settings["calendar_id"]
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    params = {
        "timeMin": (now - timedelta(days=7)).isoformat(),
        "timeMax": (now + timedelta(days=90)).isoformat(),
        "singleEvents": "true",
        "maxResults": 250,
    }
    with client(db, account) as connection:
        while True:
            r = connection.get(
                BASE + "/calendars/" + quote(calendar, safe="") + "/events",
                params=params,
            )
            r.raise_for_status()
            page = r.json()
            for item in page.get("items", []):
                owner = (
                    item.get("extendedProperties", {})
                    .get("private", {})
                    .get("assistant_source")
                )
                if owner and db.scalar(
                    select(Event.id).where(Event.source_id == owner)
                ):
                    continue
                sid = key(account.id, "calendar", calendar, item["id"])
                start = item.get("start", {})
                end = item.get("end", {})
                accepted=all(a.get("responseStatus")=="accepted" for a in item.get("attendees",[]) if a.get("self"))
                confirmed=item.get("status")=="confirmed" and accepted
                payload = {
                    "status":"confirmed" if confirmed else "unknown",
                    "location": item.get("location"),
                    "title": item.get("summary") or "Belegt",
                    "start": start.get("dateTime") or start.get("date"),
                    "end": end.get("dateTime") or end.get("date"),
                    "all_day": "date" in start,
                    "source_url": item.get("htmlLink"),
                    "destination_id": item["id"],
                    "etag": item.get("etag"),
                }
                row = db.get(Event, sid)
                if not row:
                    row = Event(id=sid, account_id=account.id, source_id=None)
                    db.add(row)
                row.payload, row.status = (
                    payload,
                    "cancelled" if item.get("status") == "cancelled" else "provider",
                )
            if not page.get("nextPageToken"):
                break
            params["pageToken"] = page["nextPageToken"]


def authorized_mail(account, source):
    label = account.settings.get("trusted_event_label")
    return bool(
        source.source_type == "mail"
        and label
        and label in source.meta.get("provider_labels", [])
    )


def confirmed_mail(db, source, account):
    import re
    from .queue import record

    if not authorized_mail(account, source):
        return False
    # Exact bounded template and provider-side account label are both required.
    # A quoted request, extra instructions or a missing end cannot match.
    match = re.fullmatch(
        r"Termin bestätigt: ([^\n]{1,150})\nBeginn: (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2}))\nEnde: (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2}))",
        source.text.strip(),
    )
    if not match:
        return False
    try:
        first, last = (datetime.fromisoformat(v) for v in match.groups()[1:])
    except ValueError:
        return False
    if not first < last <= first + timedelta(days=1):
        return False
    prior = db.get(Event, key(source.id, "event_links", "mail"))
    provenance = {
        k: v
        for k, v in (prior.payload if prior else {}).items()
        if k in {"destination_id", "etag"}
    }
    record(
        db,
        Event,
        source,
        {
            **provenance,
            "status": "confirmed",
            "title": match[1],
            "start": first.isoformat(),
            "end": last.isoformat(),
            "evidence": match[0],
        },
        "candidate"
        if enabled() and account.settings.get("auto_calendar")
        else "simulated",
        "mail",
    )
    return True
