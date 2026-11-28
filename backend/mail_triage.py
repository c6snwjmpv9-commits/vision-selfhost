"""Local triage for inbox mail. No external calendar or mailbox writes."""
import re
from datetime import datetime
from email.utils import parseaddr
from zoneinfo import ZoneInfo

from .db import Event, Notification, key
from .queue import record

BERLIN = ZoneInfo("Europe/Berlin")
# Restrict repairs to byte sequences that round-trip to one UTF-8 character.
def repair(text):
    def decode(match):
        for encoding in ("cp1252", "latin1"):
            try:
                return match[0].encode(encoding).decode("utf8")
            except UnicodeError:
                continue
        return match[0]
    return re.sub(r"(?:[ÃÂ].|â..)", decode, text)


def domain(source):
    return parseaddr(source.meta.get("sender") or "")[1].lower().partition("@")[2]


def current_text(source):
    body = re.split(r"(?im)^\s*(?:_{8,}|Microsoft Teams[- ]Besprechung|Von: |From: |Am .{3,120} schrieb|On .{3,120} wrote:|>+|-----Original)", source.text, maxsplit=1)[0]
    return re.sub(r"https?://\S+", "", body)


def course_mail(source):
    host = domain(source)
    return host == "isis.tu-berlin.de" or (
        host == "tu-berlin.de" and "-> Foren ->" in source.text
        and "isis.tu-berlin.de/mod/forum/" in source.text.replace("tu-\nberlin", "tu-berlin")
    )


def broadcast(source):
    subject = source.meta.get("subject") or ""
    host = domain(source)
    return bool(course_mail(source) or "CATEGORY_PROMOTIONS" in source.meta.get("provider_labels", [])
                or host.startswith(("news.", "mkt.", "newsletter."))
                or host in {"aliexpress.com", "isis.tu-berlin.de", "customeremail.microsoftrewards.com"}
                or re.search(r"black friday|richtlinien|angebotsaktion|allgemeinen geschäftsbedingungen|\[TUB: (?:Studium|Ausschreibungen)\]|personal access token|sicherheitsvorfall", subject, re.I))


def eligible(source, candidate):
    kind, line = candidate["kind"], candidate["evidence"]
    if kind == "fact":
        return True
    if broadcast(source) or line not in current_text(source):
        return False
    if kind == "event":
        return bool(re.search(r"(?:passt|können wir|wollen wir|hast du zeit|haben sie zeit|terminvorschlag|einladung zum|termin (?:bestätigt|abgesagt|verschoben)|mittwoch oder donnerstag)", line, re.I))
    if kind == "question":
        return bool(re.search(r"\b(?:kannst du|könn(?:en sie|t ihr)|würde[nst]* (?:sie|du)|hast du|haben sie|wann|wer übernimmt|wie sollen wir|passt dir)\b", line, re.I))
    return True


def academic_notice(db, source):
    from integrations.academic import lecture_only
    if not course_mail(source) or lecture_only(source.meta.get("subject") or ""):
        return
    content = " ".join(source.text.split())
    subject = source.meta.get("subject", "")
    if subject.startswith("Bestätigung für die Aufgabenabgabe") and "haben eine Lösung für die Aufgabe" in content:
        from .db import Task
        title = subject.partition(" - ")[2] or subject
        record(db, Task, source, {"title": title, "academic_kind": "report" if re.search("praktikum|protokoll", title, re.I) else "homework", "due": None, "evidence": subject}, "confirmed_done", "submission")
        return
    lab_rule = re.search(r"die Protokollabgabe erfolgt exakt zwei Wochen nach dem jeweiligen Labortermin", content, re.I)
    if lab_rule:
        record(db, Notification, source, {"title": subject.partition(":")[0] + " · Protokollabgabe zwei Wochen nach dem jeweiligen Labortermin", "at": source.received_at}, "delivered", "course-change")
        return
    preparation = re.search(
        r"prüfungsvorbereitung|klausurvorbereitung|probeklausur|musterklausur|altklausur|"
        r"vorbereitung (?:auf|für) (?:die |eine |eure )?(?:prüfung|klausur)",
        subject + " " + content, re.I,
    )
    if preparation:
        title = subject or "Prüfungsvorbereitung"
        if preparation[0].casefold() not in title.casefold():
            title += " · Prüfungsvorbereitung"
        record(db, Notification, source, {"title": title, "at": source.received_at}, "delivered", "course-change")
        return
    if re.search(r"tutori(?:um|en|al)|tutorentermin", subject, re.I):
        previous = db.get(Notification, key(source.id, Notification.__tablename__, "course-change"))
        if previous:
            previous.status = "muted"
        return
    if "-> Ankündigungen ->" in content and re.search(r"praktikum|labor|nachholtermine", subject, re.I):
        record(db, Notification, source, {"title": subject, "at": source.received_at}, "delivered", "course-change")
        return
    if not re.search(r"tutorium|tutorial|vorlesung|übung", subject, re.I):
        return
    if re.search(r"\b(entfällt|fällt[^.!?]{0,45} aus|abgesagt|tutoriumsausfall|ausfallen)\b", content, re.I):
        detail = "Absage"
    elif re.search(r"\b(verspäten|später)\b", content, re.I):
        minutes = re.search(r"\b(\d{1,3})\s*min(?:uten)?\b", content, re.I)
        detail = ("Beginn etwa " + minutes[1] + " Minuten später") if minutes else "Beginn verspätet"
    else:
        return
    record(db, Notification, source, {"title": subject + " · " + detail, "at": source.received_at}, "delivered", "course-change")


def booking(db, source):
    if domain(source) != "email.apple.com" or source.meta.get("subject", "").casefold() != "bestätigung eines termins für carry-in-service":
        return False
    match = re.search(r"Datum:\s*(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+Zeit:\s*(\d{1,2}):(\d\d)\s*(AM|PM)\s+(CET|CEST)\s+Ort:\s*([^\r\n]+)\s*\n([^\r\n\[]+)", source.text)
    if not match:
        return False
    day, month, year, hour, minute, period, zone, store, address = match.groups()
    try:
        if not 1 <= int(hour) <= 12:
            return False
        start = datetime(int(year), "jan feb mar apr may jun jul aug sep oct nov dec".split().index(month.lower())+1, int(day), int(hour)%12 + 12*(period=="PM"), int(minute), tzinfo=BERLIN)
    except ValueError:
        return False
    if start.tzname() != zone:
        return False
    location = store.strip() + ", " + address.strip()
    identity = key(source.account_id, "apple-service", start.isoformat(), location.casefold())
    event = db.get(Event, identity)
    if not event:
        db.add(Event(id=identity, account_id=source.account_id, source_id=source.id, status="confirmed_local", payload={"title":"Apple-Service · "+store.strip(), "start": start.isoformat(), "end": None, "location":location, "status":"confirmed"}))
    return True
