import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

MONTHS = "januar februar märz april mai juni juli august september oktober november dezember".split()
ORDINALS = "ersten zweiten dritten vierten fünften sechsten siebten achten neunten zehnten elften zwölften".split()


def commitment(text):
    return bool(
        re.search(
            r"\bich\b.{0,100}\b(?:schreib(?:e|en)?|meld(?:e|en)?|antworte(?:n)?)\b",
            text,
            re.I,
        )
        and not re.search(r"\b(?:nicht|vielleicht|eventuell)\b|\?", text, re.I)
    )


def due_day(text, received):
    ref = datetime.fromtimestamp(received, ZoneInfo("Europe/Berlin")).date()
    m = re.search(r"\b(\d{1,2})\s*\.\s*(\d{1,2})(?:\.\s*(\d{4})\b)?(?!\d)", text)
    if m:
        day, month = int(m[1]), int(m[2])
        year = int(m[3]) if m[3] else ref.year
    else:
        m = re.search(
            r"\b(\d{1,2}\.?|"
            + "|".join(ORDINALS)
            + r")\s+("
            + "|".join(MONTHS)
            + r")(?:\s+(\d{4}))?\b",
            text.lower(),
        )
        if not m:
            return None
        token = m[1].rstrip(".")
        day = int(token) if token.isdigit() else ORDINALS.index(token) + 1
        month = MONTHS.index(m[2]) + 1
        year = int(m[3]) if m[3] else ref.year
    try:
        candidate = date(year, month, day)
        # Without a year, a past date needs clarification, not a guessed rollover.
        return candidate.isoformat() if m[3] or candidate >= ref else None
    except ValueError:
        return None


def personal_call(text, received):
    """An outgoing, dated promise to call, including German separable verbs."""
    if re.search(r"\?|\b(?:nicht|vielleicht|falls|eventuell|würde|könnte|müsste|wenn|kann|konnte|wollte|sollte|gestern|habe angerufen)\b", text, re.I):
        return None
    if not re.search(r"\bich\s+(?:ruf[e]?\b[^!?]{0,130}\ban\b|werde\b[^!?]{0,130}\banrufen\b)|\bruf[e]?\s+ich\b[^!?]{0,130}\ban\b", text, re.I):
        return None
    result = due_day(text, received)
    weekdays = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
    weekday = next((i for i, label in enumerate(weekdays) if re.search(r"\b" + label + r"\b", text, re.I)), None)
    if result:
        return result if weekday is None or date.fromisoformat(result).weekday() == weekday else None
    if weekday is None:
        return None
    ordinal = re.search(r"\b(?:am|den)\s+(\d{1,2})\.(?!\s*\d)", text)
    if not ordinal:
        return None
    from datetime import timedelta
    today = datetime.fromtimestamp(received, ZoneInfo("Europe/Berlin")).date()
    for offset in range(32):
        day = today + timedelta(days=offset)
        if day.day == int(ordinal[1]) and day.weekday() == weekday:
            return day.isoformat()
    return None


def visit_day(text, received, direction, group=False):
    if group or direction != "incoming" or re.search(r"\?|\b(vielleicht|nicht|eventuell|wenn|falls|könnte|kann|würde)\b", text, re.I):
        return None
    if not re.search(r"\b(?:ich|wir)\s+komm(?:e|en)?\b", text, re.I) or not re.search(r"\b(?:zu dir|bei dir vorbei|dich besuchen)\b", text, re.I):
        return None
    from datetime import timedelta
    day = datetime.fromtimestamp(received, ZoneInfo("Europe/Berlin")).date()
    if re.search(r"\bheute\b", text, re.I):
        return day.isoformat()
    if re.search(r"\bmorgen\b", text, re.I):
        return (day + timedelta(days=1)).isoformat()
    return due_day(text, received)


def appointment_suggestion(text, received, start=None, end=None):
    """Prefill an appointment form while leaving the final choice to the owner."""
    from datetime import time, timedelta

    zone = ZoneInfo("Europe/Berlin")
    clock = r"(?:[01]?\d|2[0-3])(?::[0-5]\d)?"
    window = re.search(rf"\b({clock})\s*(?:Uhr\s*)?(?:bis|[–—-])\s*({clock})\s*Uhr\b", text, re.I)
    if re.search(r"\boder\b", text, re.I):
        window = None
        text = ""

    def at(day, value):
        hour, _, minute = value.partition(":")
        wall = datetime.combine(day, time(int(hour), int(minute or 0)), zone)
        return wall if wall.utcoffset() == wall.replace(fold=1).utcoffset() else None

    if start and len(start) > 10:
        beginning = datetime.fromisoformat(start)
    else:
        relative = re.search(r"\b(übermorgen|morgen|heute)\b", text, re.I)
        day = start or due_day(text, received)
        if not day and relative:
            offset = {"heute": 0, "morgen": 1, "übermorgen": 2}[relative[0].lower()]
            day = (datetime.fromtimestamp(received, zone).date() + timedelta(days=offset)).isoformat()
        weekdays = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
        named = [i for i, name in enumerate(weekdays) if re.search(r"\b" + name + r"\b", text, re.I)]
        if not day and len(named) == 1 and not re.search(r"\b(?:letzten|vergangenen)\b", text, re.I):
            reference = datetime.fromtimestamp(received, zone).date()
            day = (reference + timedelta(days=(named[0] - reference.weekday()) % 7)).isoformat()
        single = re.search(rf"\bum\s+({clock})(?:\s*Uhr\b|(?=[.!?,\s]*$))|\b({clock})\s*Uhr\b", text, re.I)
        value = window[1] if window else next((part for part in single.groups() if part), None) if single else None
        beginning = at(date.fromisoformat(day), value) if day and value else None
    if beginning is None:
        return {"start": day, "end": end, "estimated_end": False}
    if end:
        return {"start": beginning.isoformat(), "end": end, "estimated_end": False}
    local = beginning.astimezone(zone)
    ending = at(local.date(), window[2]) if window else None
    if ending and ending > local:
        return {"start": beginning.isoformat(), "end": ending.isoformat(), "estimated_end": False}
    ending = datetime.fromtimestamp(beginning.timestamp() + 3600, zone)
    return {"start": beginning.isoformat(), "end": ending.isoformat(), "estimated_end": True}


def appointment_title(text, contact=None, group=False):
    if re.search(r"\b(?:bib|bibliothek)\b", text, re.I):
        subject = "Treffen in der Bibliothek"
    elif re.search(r"\b(?:mittagessen|abendessen|essen gehen)\b", text, re.I):
        subject = "Gemeinsam essen"
    elif re.search(r"\b(?:anruf\w*|telefonier\w*|rückruf|ruf\w*\b.{0,50}\ban)\b", text, re.I):
        subject = "Telefonat"
    elif re.search(r"besuch|vorbeikomm|\bvorbei\b", text, re.I):
        subject = "Besuch"
    elif re.search(r"besprechung|meeting", text, re.I):
        subject = "Besprechung"
    else:
        subject = "Treffen"
    return f"{subject} {'·' if group else 'mit'} {contact[:100]}" if contact else subject
