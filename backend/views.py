import os
from pathlib import Path
from datetime import date, datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo
from sqlalchemy import or_, select
from .db import Account, Approval, Cursor, Draft, Event, Task, Notification, key


def delivered_notices():
    hours = Notification.payload["hours"].as_integer()
    at = Notification.payload["at"].as_float()
    now = datetime.now().timestamp()
    return (select(Notification)
            .where(Notification.status == "delivered",
                   or_(hours.is_(None), (hours == 24) & (at + 86400 > now)))
            .order_by(at.desc(), Notification.id.desc()))


def items(db, model, limit=500, *, deferred=False):
    missing = (
        {
            sid
            for row in db.scalars(select(Cursor).where(Cursor.status == "coverage"))
            for sid in row.payload.get("missing", [])
        }
        if model in {Task, Event}
        else set()
    )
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
    if model == Task:
        # ISIS also exports historical opening events without a submission deadline.
        zone = ZoneInfo("Europe/Berlin")
        lookback = os.getenv("VISION_TASK_LOOKBACK_DAYS", "30")
        cutoff = None if lookback == "all" else datetime.now(zone).date() - timedelta(days=int(lookback))

        def recent(provider, due, start):
            value = due or start
            if cutoff is None or provider != "isis" or not value:
                return True
            try:
                instant = datetime.fromisoformat(value)
            except (TypeError, ValueError):
                return True
            return (instant.astimezone(zone) if instant.tzinfo else instant).date() >= cutoff

        rows = db.execute(query.add_columns(Account.provider, Source.meta["start"].as_string())
                          .join(Account, Account.id == Task.account_id)
                          .outerjoin(Source, Source.id == Task.source_id)
                          .where(Task.status.not_in(("linked", "withdrawn"))))
        records = list(islice((r for r, provider, start in rows
                               if recent(provider, r.payload.get("due"), start)), limit))
    elif model == Approval:
        zone = ZoneInfo("Europe/Berlin")
        now = datetime.now(zone)
        year, month = now.year, now.month
        semester_start = date(year, 10 if month >= 10 else 4, 1) if month >= 4 else date(year - 1, 10, 1)

        def current(context, payload, received):
            value = payload.get("end") or payload.get("start")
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
                               if deferred or current(context, r.payload, received)), limit))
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


def calendar_entries(db):
    return [
        e
        for e in items(db, Event)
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


def overview(db, day=None):
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Europe/Berlin")
    day = day or datetime.now(zone).date()

    def today(e):
        if not e.get("start"):
            return False
        start = datetime.fromisoformat(e["start"])
        return (start.astimezone(zone).date() if start.tzinfo else start.date()) == day

    tasks = [
        t
        for t in items(db, Task)
        if t["status"] not in {"manual_done", "confirmed_done"}
    ]
    order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
    tasks.sort(key=lambda t: (order.get(t.get("priority"), 2), t.get("due") or "9999"))
    return {
        "agenda": [e for e in calendar_entries(db) if today(e)],
        "tasks": tasks[:3],
        "deadlines": sorted(
            [
                t
                for t in tasks
                if t.get("due")
                and db.get(Account, t["account_id"]).context == "university"
            ],
            key=lambda t: t["due"],
        )[:4],
        "decisions": [a for a in items(db, Approval) if a["status"] == "pending"],
        "drafts": items(db, Draft),
        "accounts": accounts(db),
        "notices": [{k: n.get(k) for k in ("id", "account_id", "title", "at", "status")}
                    for n in items(db, Notification)[:12]],
        "conflicts": [e for e in items(db, Event) if e["status"] == "review"],
    }
