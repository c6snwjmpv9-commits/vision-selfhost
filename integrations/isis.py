import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import httpx
from icalendar import Calendar
from backend.db import Account, Cursor, Event, Notification, Source, Task, key, utc
from backend.queue import capture, record
from .academic import category, is_closing, is_opening

LIMIT = 1_000_000
ZONE = ZoneInfo("Europe/Berlin")
OFFSETS = (24,)


def feed(url, provider="isis"):
    host = {"isis": "isis.tu-berlin.de", "moses": "moseskonto.tu-berlin.de"}[provider]
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != host
        or parsed.port not in (443, None)
        or parsed.username
        or parsed.password
    ):
        raise ValueError("ISIS-Quelle nicht zugelassen")
    with httpx.stream("GET", url, timeout=20, follow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("ISIS-Quelle nicht erreichbar")
        buf = bytearray()
        for chunk in response.iter_bytes():
            buf.extend(chunk)
            if len(buf) > LIMIT:
                raise ValueError("Feed zu groß")
    return bytes(buf)


def field(item, name):
    value = item.get(name)
    if value is None:
        return None
    value = getattr(value, "dt", value)
    if isinstance(value, datetime) and value.tzinfo:
        value = value.astimezone(timezone.utc)
    return value.isoformat() if isinstance(value, date) else str(value)


def safe_link(raw):
    if not raw:
        return None
    from urllib.parse import parse_qsl, urlunsplit, urlencode

    parsed = urlsplit(raw)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "isis.tu-berlin.de"
        or not parsed.path.startswith(("/mod/", "/course/", "/calendar/view.php"))
    ):
        return None
    params = [
        (k, v)
        for k, v in parse_qsl(parsed.query)
        if k in {"id", "course", "courseid", "time"} and v.isdigit()
    ]
    return urlunsplit(("https", parsed.netloc, parsed.path, urlencode(params), ""))


def occurrences(cal, reference):
    import recurring_ical_events

    series = {
        str(c.get("UID"))
        for c in cal.walk("VEVENT")
        if c.get("RRULE") or c.get("RDATE")
    }
    if not series:
        return cal.walk()
    subset = Calendar()
    output = []
    for c in cal.subcomponents:
        if c.name == "VTIMEZONE":
            subset.add_component(c)
            continue
        if str(c.get("UID")) not in series or c.name != "VEVENT":
            output.append(c)
            continue
        rule = c.get("RRULE")
        if rule and (
            str(rule.get("FREQ", [""])[0])
            not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
            or any(k in rule for k in ("BYSECOND", "BYMINUTE", "BYHOUR"))
        ):
            raise ValueError("Serienfrequenz außerhalb des Importlimits")
        start = getattr(c.get("DTSTART"), "dt", None)
        if start and start.year < reference.year - 10:
            raise ValueError("Serienbeginn außerhalb des Importlimits")
        subset.add_component(c)
    if len(subset.subcomponents) > 300:
        raise ValueError("Zu viele Serienkomponenten")
    expanded = recurring_ical_events.of(subset).between(
        reference - timedelta(days=7), reference + timedelta(days=91)
    )
    if len(expanded) > 3000:
        raise ValueError("Zu viele Serieninstanzen")
    return output + expanded


def ingest(db, account, data, reference=None):
    if account.context != "university" or len(data) > LIMIT:
        raise ValueError("Import nicht zugelassen")
    cal = Calendar.from_ical(data)
    if cal.name != "VCALENDAR":
        raise ValueError("Kein vollständiger Kalenderfeed")
    kind = "moses" if account.provider == "moses" else "isis"
    seen = set()
    ignored = set()
    today = (reference or datetime.now(ZONE)).date().isoformat()
    pause = account.settings.get("course_pause", {})
    terms = pause.get("terms", []) if pause.get("from", "") <= today < pause.get("until", "") else []
    matcher = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, terms)) + r")(?!\w)", re.I) if terms else None
    for item in occurrences(cal, reference or datetime.now(ZONE)):
        if item.name not in ("VEVENT", "VTODO"):
            continue
        uid = field(item, "UID")
        if not uid:
            raise ValueError("UID fehlt")
        identity = key(uid, field(item, "RECURRENCE-ID"))
        category_field = item.get("CATEGORIES")
        course = field(item, "X-MOODLE-COURSE-NAME") or (
            category_field.to_ical().decode() if hasattr(category_field, "to_ical") else None)
        if matcher and matcher.search((course or "") + " " + (field(item, "SUMMARY") or "")):
            ignored.add(key(account.id, kind, identity))
            continue
        seen.add(identity)
        original = db.get(Source, key(account.id, kind, identity))
        sequence = int(item.get("SEQUENCE", 0))
        stamp = field(item, "DTSTAMP")
        if original and (sequence, stamp or "") < (
            original.meta["sequence"],
            original.meta.get("stamp") or "",
        ):
            continue
        title = field(item, "SUMMARY") or "Ohne Titel"
        start = field(item, "DTSTART")
        due = field(item, "DUE")
        academic_kind = category(title)
        if academic_kind:
            # DTSTART can identify publication or the opening of registration.
            # A window ending on an exclusive all-day DTEND is not a proven deadline.
            if (
                not due
                and is_closing(title)
                and not is_opening(title)
                and item.name == "VEVENT"
            ):
                due = start
        elif (
            not due
            and item.name == "VEVENT"
            and not is_opening(title)
            and re.search(r"abgabe|fällig|deadline|quiz.*schließ", title, re.I)
        ):
            due = start
        deadline = bool(due or academic_kind)
        meta = dict(
            uid=uid,
            sequence=sequence,
            stamp=stamp,
            start=start,
            end=field(item, "DTEND"),
            due=due,
            academic_kind=academic_kind,
            title=title,
            location=field(item, "LOCATION"),
            deadline=deadline,
            recurrence=bool(
                item.get("RRULE") or item.get("RDATE") or item.get("EXDATE")
            ),
            recurrence_id=field(item, "RECURRENCE-ID"),
            rrule=item["RRULE"].to_ical().decode() if item.get("RRULE") else None,
            status=field(item, "STATUS"),
            course=course,
            module=field(item, "X-MOODLE-MODULE-NAME"),
            source_url=safe_link(field(item, "URL")) if kind == "isis" else None,
        )
        body = title + "\n" + (field(item, "DESCRIPTION") or "")
        # Export timestamps can change on every download. Only material changes
        # should reopen a decision. Course metadata can be enriched in place.
        bookkeeping = {"stamp", "sequence", "course"}
        if original and original.text == body and all(
            original.meta.get(k) == meta.get(k) for k in (original.meta.keys() | meta.keys()) - bookkeeping
        ):
            if original.meta != meta:
                original.meta = meta
                original.content_hash = key(body, meta)
            continue
        capture(
            db,
            account.id,
            kind,
            identity,
            body,
            utc(),
            meta,
        )
    from sqlalchemy import select

    known = db.scalars(
        select(Source).where(
            Source.account_id == account.id, Source.source_type == kind
        )
    )
    missing = [s.id for s in known if s.provider_item_id not in seen]
    sid = key(account.id, "isis-coverage")
    report = db.get(Cursor, sid)
    if not report:
        report = Cursor(id=sid, account_id=account.id, status="coverage")
        db.add(report)
    if terms:
        ignored.update(set((report.payload or {}).get("ignored", [])) & set(missing))
    report.payload = {"ignored": sorted(ignored), "missing": missing, "checked_at": utc()}
    return len(seen)


def materialize(db, source):
    coverage = db.get(Cursor, key(source.account_id, "isis-coverage"))
    if coverage and source.id in coverage.payload.get("ignored", []):
        return "IGNORED"
    m = source.meta
    due = m["due"]
    state = (
        "review"
        if m["recurrence"]
        or m["status"] in {"CANCELLED","TENTATIVE"}
        or (not due and m["status"]!="CONFIRMED")
        or (m.get("academic_kind") and not due)
        or not (due or m["start"])
        else "simulated"
    )
    previous_event = db.get(Event, key(source.id, "event_links", ""))
    target = {
        k: v
        for k, v in (previous_event.payload if previous_event else {}).items()
        if k in {"etag", "destination_id"}
    }
    from backend.routing import enabled

    live_candidate = (
        enabled()
        and state != "review"
        and db.get(Account, source.account_id).settings.get("auto_calendar")
    )
    record(
        db,
        Event,
        source,
        {
            **target,
            "status": "confirmed" if state != "review" else "unknown",
            "point": bool(due),
            "title": m["title"],
            "academic_kind": m.get("academic_kind"),
            "start": due or m["start"],
            "end": m["end"],
            "all_day": len(due or m["start"] or "") == 10,
            "uid": m["uid"],
            "recurrence_id": m["recurrence_id"],
            "source_url": m.get("source_url"),
        },
        "candidate" if live_candidate else state,
    )
    if source.source_type == "moses":
        from .moses import report_due
        report_due(db, source, m["start"], state != "review" and not m["deadline"])
    if state=="review" and not m["deadline"] and m["status"]!="CANCELLED":
        from backend.db import Approval
        record(db,Approval,source,{"kind":"event","title":m["title"],"start":m["start"],"end":m["end"],"status":"proposed","evidence":m["title"],"location":m.get("location"),"recurrence":m["recurrence"]},"pending","calendar")
    previous = db.get(Task, key(source.id, "tasks", ""))
    if not m["deadline"] and not previous:
        return state.upper()

    status = (
        previous.status
        if previous and previous.status in {"manual_done", "confirmed_done"}
        else "unknown"
    )
    if not m["deadline"] or m["status"] == "CANCELLED":
        if status == "unknown":
            status = "withdrawn"
    record(
        db,
        Task,
        source,
        {
            "title": m["title"],
            "academic_kind": m.get("academic_kind"),
            "course": m.get("course"),
            "due": due,
            "deadline_verified": state != "review",
            "priority": "normal",
            "source_url": m.get("source_url"),
        },
        status,
    )
    from .academic_links import reconcile_mail_tasks

    reconcile_mail_tasks(db, source)
    for hours in OFFSETS:
        deadline = datetime.fromisoformat(due) if due and "T" in due else None
        active = bool(
            deadline and deadline.tzinfo and state != "review" and status == "unknown"
        )
        when = deadline.timestamp() - hours * 3600 if active else None
        prior = db.get(Notification, key(source.id, "notifications", str(hours)))
        same = prior and prior.payload.get("at") == when and prior.status == "delivered"
        record(
            db,
            Notification,
            source,
            {"at": when, "hours": hours, "title": m["title"]},
            "delivered" if same else "scheduled" if active else "inactive",
            str(hours),
        )
    return state.upper()
