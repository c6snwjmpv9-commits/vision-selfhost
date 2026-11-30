import os
from pathlib import Path
from datetime import date, datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo
from sqlalchemy import or_, select
from .db import Account, Approval, Cursor, Draft, Event, Task, Notification, key


def upcoming(value, now):
    if not value:
        return True
    try:
        instant = datetime.fromisoformat(value)
        if len(value) == 10:
            return instant.date() >= now.date()
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=now.tzinfo)
        return instant > now
    except (ValueError, TypeError):
        return False


def task_period(value, now):
    if not value:
        return "soon"
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return "unknown"
    if len(value) == 10:
        day = when.date()
        expired = day < now.date()
    else:
        when = when.astimezone(now.tzinfo) if when.tzinfo else when.replace(tzinfo=now.tzinfo)
        day = when.date()
        expired = when <= now
    if expired:
        return "past"
    return "soon" if day < now.date() + timedelta(days=14) else "later"


def delivered_notices():
    hours = Notification.payload["hours"].as_integer()
    at = Notification.payload["at"].as_float()
    now = datetime.now().timestamp()
    return (select(Notification)
            .where(Notification.status == "delivered",
                   or_(hours.is_(None), (hours == 24) & (at + 86400 > now)))
            .order_by(at.desc(), Notification.id.desc()))


def items(db, model, limit=500, *, deferred=False, now=None, event_filter=None, task_window=None):
    coverage = [c.payload for c in db.scalars(select(Cursor).where(Cursor.status == "coverage"))]
    missing = {sid for report in coverage for sid in report.get("missing", [])}
    ignored = {sid for report in coverage for sid in report.get("ignored", [])}
    from .db import Source

    from .places import details, index, resolve
    from .solutions import suggestion
    from .db import Case

    query = select(model)
    if model == Notification:
        query = delivered_notices()
    if model == Draft:
        query = query.where(
            Draft.status != "archived",
            ~Draft.payload["body"].as_string().startswith("[BITTE ERGÄNZEN]"),
        ).outerjoin(Source, Source.id == Draft.source_id).order_by(
            Source.received_at.desc().nulls_last(), Draft.id,
        )
    if model == Approval:
        query = query.where(Approval.status == ("deferred" if deferred else "pending"))
    if ignored:
        query = query.where(or_(model.source_id.is_(None), model.source_id.not_in(ignored)))
    if model == Task:
        now = now or datetime.now(ZoneInfo("Europe/Berlin"))
        history = os.getenv("VISION_TASK_LOOKBACK_DAYS", "30")
        def visible_task(record, context, start):
            value = record.payload.get("due") or start
            if task_window:
                return task_period(value, now) == task_window
            if context != "university" or upcoming(value, now):
                return True
            if record.status not in {"manual_done", "confirmed_done"}:
                return False
            return history == "all" or upcoming(value, now - timedelta(days=int(history)))

        rows = db.execute(query.add_columns(Account.context, Source.meta["start"].as_string())
                          .join(Account, Account.id == Task.account_id)
                          .outerjoin(Source, Source.id == Task.source_id)
                          .where(Task.status.not_in(("linked", "withdrawn")))
                          .order_by(Task.payload["due"].as_string().asc().nulls_last(), Task.id))
        records = list(islice((r for r, context, start in rows if visible_task(r, context, start)), limit))
    elif model == Approval:
        zone = ZoneInfo("Europe/Berlin")
        now = now or datetime.now(zone)
        year, month = now.year, now.month
        semester_start = date(year, 10 if month >= 10 else 4, 1) if month >= 4 else date(year - 1, 10, 1)

        def current(context, payload, received):
            value = payload.get("due") or payload.get("end") or payload.get("start")
            try:
                if value:
                    instant = datetime.fromisoformat(value)
                    instant = instant.astimezone(zone) if instant.tzinfo else instant.replace(tzinfo=zone)
                    return instant.date() >= now.date() if len(value) == 10 else instant >= now
                return context != "university" or received is None or (
                    datetime.fromtimestamp(received, zone).date() >= semester_start
                )
            except (ValueError, TypeError, OverflowError):
                return False

        rows = db.execute(
            query.add_columns(Account.context, Source.received_at)
            .join(Account, Account.id == Approval.account_id)
            .outerjoin(Source, Source.id == Approval.source_id)
            .order_by(Source.received_at.desc().nulls_last(), Approval.id)
        )
        records = list(islice((r for r, context, received in rows
                               if r.source_id not in missing and (deferred or current(context, r.payload, received))), limit))
    elif model == Event and event_filter:
        records = [r for r in db.scalars(query.where(Event.status.in_(CALENDAR_STATUSES | {"review"})))
                   if r.source_id not in missing and event_filter(r)]
    else:
        records = list(db.scalars(query.limit(limit)))
    relevant = model in {Approval, Task, Event}
    ids = {r.source_id for r in records if (relevant or model == Case) and r.source_id}
    sources = (
        {s.id: s for s in db.scalars(select(Source).where(Source.id.in_(ids)))}
        if ids
        else {}
    )
    from integrations.academic import lecture_only
    uni = set(db.scalars(select(Account.id).where(Account.context == "university")))
    records = [r for r in records if not (
        r.account_id in uni and lecture_only(r.payload.get("title") or "")
    )]
    places = {}
    for r in records:
        source = sources.get(r.source_id)
        if relevant:
            location = r.payload.get("location") or (
                source.meta.get("location") if source else None
            )
            evidence = r.payload.get("evidence") or ""
            place = details(evidence, location)
            if not place and source:
                place = details(source.text)
            places[r.id] = place
    unresolved = {
        r.account_id
        for r in records
        if places.get(r.id) and places[r.id]["name"] and not places[r.id]["address"]
    }
    known = (
        index(db.scalars(select(Source).where(Source.account_id.in_(unresolved))))
        if unresolved
        else {}
    )

    def origin(r):
        source = sources.get(r.source_id)
        place = resolve(places.get(r.id), r.account_id, known)
        if model not in {Approval, Task} or not source:
            return {"place": place} if place else {}
        return {
            "place": place,
            "origin": {
                "sender": source.meta.get("sender"),
                "thread": source.meta.get("thread_title") or source.meta.get("subject"),
                "type": source.source_type,
                "at": source.received_at,
                "quote": r.payload.get("evidence") or source.text[:320],
            },
        }

    def appointment(r):
        if model != Approval or r.payload.get("kind") != "event" or r.payload.get("recurrence"):
            return {}
        if r.payload.get("status") in {"changed", "cancelled"}:
            return {}
        from .followup import appointment_suggestion, appointment_title

        source = sources.get(r.source_id)
        evidence = r.payload.get("evidence") or (source.text if source else "")
        suggestion = appointment_suggestion(
            evidence, source.received_at if source else 0,
            r.payload.get("start"), r.payload.get("end"),
        )
        suggestion["title"] = r.payload.get("title")
        if source and source.source_type in {"chat", "voice"} and not r.payload.get("corrected"):
            suggestion["title"] = appointment_title(evidence, source.meta.get("thread_title"), source.meta.get("group"))
        return {"appointment": suggestion}

    return [
        {
            **origin(r),
            **appointment(r),
            **({"solution": suggestion(r, sources.get(r.source_id))} if model in {Task, Approval, Case} else {}),
            **({"confirmation": r.payload.get("status")} if model == Event else {}),
            "coverage_uncertain": r.source_id in missing,
            **{k: v for k, v in r.payload.items() if not k.startswith("_")},
            **(r.payload.get("_calendar_edit", {}) if model == Event else {}),
            "id": r.id,
            "account_id": r.account_id,
            "source_id": r.source_id,
            "status": r.status,
        }
        for r in records
        if (model != Task or (r.status not in {"linked", "withdrawn"} and not (r.source_id in missing and r.payload.get("rule_source_id"))))
    ]


CALENDAR_STATUSES = {"simulated", "candidate", "applied", "linked", "provider", "confirmed_local"}


def calendar_entries(db, *, records=None):
    return [
        e
        for e in (items(db, Event) if records is None else records)
        if e["confirmation"] == "confirmed"
        and e["start"]
        and e["status"] in CALENDAR_STATUSES
        and not e["coverage_uncertain"]
    ]


def accounts(db):
    from .routing import enabled
    from integrations.oauth import available

    results = []
    for a in db.scalars(select(Account)):
        cursor = db.get(Cursor, key(a.id, "mail-sync"))
        whatsapp = db.get(Cursor, key(a.id, "whatsapp-local")) if a.provider == "local" else None
        results.append(
            {
                "id": a.id,
                "context": a.context,
                "provider": a.provider,
                "email": a.settings.get("email"),
                "slack_report_url": a.settings.get("report_url") if a.provider == "slack-reports" else None,
                "whatsapp_supported": a.id == "Privat" and bool(os.getenv("VISION_WHATSAPP_SWITCH")),
                "whatsapp_enabled": a.id == "Privat" and bool(os.getenv("VISION_WHATSAPP_SWITCH")) and Path(os.environ["VISION_WHATSAPP_SWITCH"]).is_file(),
                "whatsapp_last_sync": whatsapp.payload.get("last_success") if whatsapp else None,
                "oauth_available": available(db, a),
                "connector_import_at": a.settings.get("connector_import_at"),
                "connector_import_count": a.settings.get("connector_import_count"),
                "mode": "live"
                if enabled() and a.settings.get("auto_calendar")
                else "dry-run",
                "auto_calendar": bool(a.settings.get("auto_calendar")),
                "read_enabled": bool(a.settings.get("read_enabled")),
                "last_sync": cursor.payload.get("last_success")
                if cursor
                else a.settings.get("last_success"),
                "sync_error": a.settings.get("sync_error"),
            }
        )
    return results


def briefing_preference(source):
    """Match feedback within its original account, even across future deliveries."""
    from email.utils import parseaddr
    if source.source_type in {"chat", "voice"} and source.meta.get("thread"):
        kind, value = "chat", str(source.meta["thread"])
        label = source.meta.get("thread_title") or "Chat"
    elif source.source_type == "mail" and (sender := parseaddr(source.meta.get("sender") or "")[1]):
        kind, value, label = "sender", sender.casefold(), sender
    elif source.source_type in {"mail", "chat", "voice"}:
        kind, value, label = "message", source.id, source.meta.get("subject") or "Einzelne Nachricht"
    else:
        return None
    return {"id": key("briefing-preference", source.account_id, kind, value),
            "kind": kind, "title": str(label)[:160]}


def overview(db, day=None):
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Europe/Berlin")
    day = day or datetime.now(zone).date()

    def local(value):
        moment = datetime.fromisoformat(value)
        return moment.astimezone(zone) if moment.tzinfo else moment.replace(tzinfo=zone)

    def today(e):
        begin = local(e["start"])
        if begin.date() == day:
            return True
        return bool(begin.date() < day and e.get("end") and
                    local(e["end"]) > datetime.combine(day, datetime.min.time(), zone))

    tasks = [
        t
        for t in items(db, Task, task_window="soon")
        if t["status"] not in {"manual_done", "confirmed_done"}
    ]
    order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
    tasks.sort(key=lambda t: (order.get(t.get("priority"), 2), t.get("due") or "9999"))
    now = datetime.now(zone)
    academic = set(db.scalars(select(Account.id).where(Account.context == "university")))
    deadlines = sorted((t for t in tasks if t["account_id"] in academic and t.get("due")
                        and not t["coverage_uncertain"] and upcoming(t["due"], now)), key=lambda t: t["due"])
    deadline_ids = {t["id"] for t in deadlines}
    reviewed = set(db.scalars(select(Approval.source_id).where(Approval.source_id.is_not(None))))
    from .db import Source
    decisions = items(db, Approval)
    drafts = items(db, Draft)
    other_tasks = [t for t in tasks if t["id"] not in deadline_ids and not t["coverage_uncertain"]]
    prefs = list(db.scalars(select(Cursor).where(Cursor.status == "briefing-muted").order_by(Cursor.id)))
    muted = {p.id for p in prefs}
    source_ids = {r["source_id"] for r in other_tasks + decisions + drafts if r.get("source_id")}
    sources = {s.id: s for s in db.scalars(select(Source).where(Source.id.in_(source_ids)))} if source_ids else {}

    def personalized(rows):
        result = []
        for row in rows:
            source = sources.get(row.get("source_id"))
            protected = row.get("due") or row.get("academic_kind") or row.get("priority") in {"urgent", "high"}
            pref = briefing_preference(source) if source and not protected else None
            if pref and pref["id"] in muted:
                continue
            result.append({**row, "feedback": pref} if pref else row)
        return result

    def relevant_event(record):
        entry = {**record.payload, **record.payload.get("_calendar_edit", {})}
        if not entry.get("start"):
            return False
        if record.status == "review":
            return record.source_id not in reviewed and upcoming(entry.get("end") or entry["start"], now)
        try:
            return today(entry)
        except (ValueError, TypeError):
            return False

    events = items(db, Event, event_filter=relevant_event)
    return {
        "preferences": [{"id": p.id, "title": p.payload["title"], "account_id": p.account_id} for p in prefs],
        "agenda": sorted((e for e in calendar_entries(db, records=events) if today(e)), key=lambda e: local(e["start"])),
        "tasks": personalized(other_tasks)[:3],
        "deadlines": deadlines[:4],
        "decisions": personalized(decisions),
        "drafts": personalized(drafts),
        "accounts": accounts(db),
        "notices": [{k: n.get(k) for k in ("id", "account_id", "title", "at", "status")}
                    for n in items(db, Notification)[:12]],
        "conflicts": [e for e in events if e["status"] == "review" and e["source_id"] not in reviewed
                      and not e["coverage_uncertain"] and e.get("start") and upcoming(e.get("end") or e["start"], now)],
    }
