"""Provider reconciliation. Never overwrites an unfamiliar or edited event."""

import os
from datetime import datetime, timezone
from urllib.parse import quote
from backend.db import key

BASE = "https://www.googleapis.com/calendar/v3"


class GoogleCalendar:
    def __init__(self, client, calendar_id):
        self.client = client
        self.calendar_id = calendar_id
        self.events = BASE + "/calendars/" + quote(calendar_id, safe="") + "/events"

    def lookup(self, identity):
        r = self.client.get(self.events + "/" + identity)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def matches(self, uid):
        r = self.client.get(self.events, params={"iCalUID": uid, "maxResults": 2})
        r.raise_for_status()
        return r.json().get("items", [])

    def busy(self, start, end):
        body = {"timeMin": start, "timeMax": end, "items": [{"id": self.calendar_id}]}
        r = self.client.post(BASE + "/freeBusy", json=body)
        r.raise_for_status()
        calendar = r.json()["calendars"][self.calendar_id]
        return bool(calendar.get("errors") or calendar["busy"])

    def write(self, identity, body, etag):
        if etag:
            r = self.client.patch(
                self.events + "/" + identity,
                json=body,
                headers={"If-Match": etag},
                params={"sendUpdates": "none"},
            )
        else:
            r = self.client.post(
                self.events,
                json={**body, "id": identity},
                params={"sendUpdates": "none"},
            )
        r.raise_for_status()
        return r.json()


def canonical(value):
    when = datetime.fromisoformat(value)
    if when.utcoffset() is None:
        raise ValueError("Zeitzone fehlt")
    return when.astimezone(timezone.utc).isoformat()


def reconcile(provider, event, account):
    p = event.payload
    from datetime import date, time, timedelta
    from zoneinfo import ZoneInfo

    if p.get("status") != "confirmed" or not p.get("start") or p.get("recurrence"):
        return "review"
    title = p["title"]
    all_day = bool(p.get("all_day") or p.get("point"))
    if all_day:
        local = ZoneInfo("Europe/Berlin")
        start_value = p["start"]
        if "T" in start_value:
            instant = datetime.fromisoformat(start_value)
            if instant.tzinfo is None:
                return "review"
            local_time = instant.astimezone(local)
            first = local_time.date()
            title = f"{title} ({local_time:%H:%M})"
        else:
            first = date.fromisoformat(start_value)
        last = (
            date.fromisoformat(p["end"])
            if p.get("end") and not p.get("point")
            else first + timedelta(days=1)
        )
        start = datetime.combine(first, time.min, local).isoformat()
        end = datetime.combine(last, time.min, local).isoformat()
        bounds = {
            "start": {"date": first.isoformat()},
            "end": {"date": last.isoformat()},
        }
    else:
        if not p.get("end"):
            return "review"
        start, end = canonical(p["start"]), canonical(p["end"])
        bounds = {"start": {"dateTime": start}, "end": {"dateTime": end}}
    if datetime.fromisoformat(start) >= datetime.fromisoformat(end):
        return "review"
    identity = (
        key(account.id, p.get("uid"), p.get("recurrence_id"))
        if p.get("uid")
        else key(account.id, getattr(event, "id", event.source_id))
    )
    existing = provider.lookup(identity)
    if p.get("destination_id") and not existing:
        return "review"
    if existing:
        owner = existing.get("extendedProperties", {}).get("private", {})
        if (
            owner.get("assistant_source") != event.source_id
            or existing.get("attendees")
            or existing.get("status") == "cancelled"
        ):
            return "review"
        same_bounds = (
            all(
                existing.get(side, {}).get("date") == bounds[side]["date"]
                for side in bounds
            )
            if all_day
            else all(
                existing.get(side, {}).get("dateTime")
                and canonical(existing[side]["dateTime"]) == bounds[side]["dateTime"]
                for side in bounds
            )
        )
        if existing["summary"] == title and same_bounds:
            event.payload = {**p, "destination_id": identity, "etag": existing["etag"]}
            return "linked"
        if existing["etag"] != p.get("etag"):
            return "review"
    if p.get("uid") and any(
        row["id"] != identity for row in provider.matches(p["uid"])
    ):
        return "review"
    if not p.get("point") and provider.busy(start, end):
        return "review"
    if (
        os.getenv("DRY_RUN", "true").lower() != "false"
        or os.getenv("AUTO_CALENDAR_ENABLED") != "true"
        or not account.settings.get("auto_calendar")
    ):
        return "dry-run"
    body = {
        "summary": title,
        **bounds,
        "transparency": "transparent" if p.get("point") else "opaque",
        "extendedProperties": {"private": {"assistant_source": event.source_id}},
    }
    result = provider.write(identity, body, existing["etag"] if existing else None)
    event.payload = {**p, "destination_id": result["id"], "etag": result["etag"]}
    return "applied"
