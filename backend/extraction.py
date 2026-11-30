import re
from datetime import datetime, timedelta
from typing import Literal, Protocol
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field
from .db import Account, Approval, Event, Fact, key
from .queue import record

ZONE = ZoneInfo("Europe/Berlin")


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["event", "task", "deadline", "question", "business_issue", "fact"]
    evidence: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=300)
    start: str | None = None
    status: Literal["confirmed", "proposed", "changed", "cancelled", "unknown"] = (
        "unknown"
    )


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    candidates: list[Candidate] = Field(max_length=32)
    uncertainties: list[str] = Field(default_factory=list)


class Model(Protocol):
    external: bool
    name: str

    def extract(self, text: str, received: float, context: str) -> Extraction: ...


def timestamp(text, received):
    iso = re.search(
        r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)?\b", text
    )
    if iso:
        dt = datetime.fromisoformat(iso[0])
    else:
        day = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", text)
        time = re.search(r"\b(\d{1,2}):(\d\d)\b", text)
        if not time or not (day or re.search(r"\b(heute|morgen)\b", text, re.I)):
            return None
        ref = datetime.fromtimestamp(received, ZONE) + timedelta(
            days=int(bool(re.search(r"\bmorgen\b", text, re.I)))
        )
        dt = (
            datetime(int(day[3]), int(day[2]), int(day[1]))
            if day
            else ref.replace(tzinfo=None)
        )
        dt = dt.replace(hour=int(time[1]), minute=int(time[2]), second=0, microsecond=0)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZONE)
        if dt.utcoffset() != dt.replace(fold=1).utcoffset():
            return None
    return dt.isoformat()


class LocalModel:
    external = False
    name = "local-rules-v1"

    def extract(self, text, received, context):
        found = []
        if re.search(r"abmelden|newsletter|unsubscribe", text, re.I):
            return Extraction(priority="low", candidates=[])
        for line in text.splitlines()[:32]:
            evidence = line[:2000].strip()
            if not evidence:
                continue
            kind = "fact"
            if context == "business" and re.search(
                r"fehler|funktioniert nicht|ausfall|defekt", line, re.I
            ):
                kind = "business_issue"
            elif re.search(
                r"termin|treffen|besprechung|mittwoch oder donnerstag", line, re.I
            ):
                kind = "event"
            elif "?" in line:
                kind = "question"
            elif re.search(r"frist|abgabe", line, re.I):
                kind = "deadline"
            elif re.search(r"aufgabe|bitte erledigen", line, re.I):
                kind = "task"
            try:
                start = (
                    timestamp(evidence, received)
                    if kind in {"deadline", "event", "task"}
                    else None
                )
            except ValueError:
                start = None
            status = "proposed"
            if (
                start
                and re.search(r"\bbestätigt\b", line, re.I)
                and not re.search(r"\?|\b(oder|nicht|unklar|vielleicht)\b", line, re.I)
            ):
                status = "confirmed"
            if re.search(r"abgesagt|verschoben", line, re.I):
                status = "cancelled" if "abgesagt" in line.lower() else "changed"
            found.append(
                Candidate(
                    kind=kind,
                    title=evidence[:220],
                    evidence=evidence,
                    start=start,
                    status=status,
                )
            )
        priority = (
            "urgent"
            if re.search(r"\b(dringend|produktionsausfall|urgent)\b", text, re.I)
            else "normal"
        )
        return Extraction(candidates=found, priority=priority)


MISSED_ATTENDANCE = re.compile(
    r"\b(?:habe|hab|haben|hat|hatte[n]?)\b[^.!?]{0,140}\b(?:verpasst|versäumt)\b"
    r"|\b(?:konnte[n]?|war(?:en)?)\b[^.!?]{0,120}\bnicht\b[^.!?]{0,90}"
    r"\b(?:teilnehmen|dabei|anwesend|kommen|hingehen)\b", re.I)


def extract(db, source, model=None):
    account = db.get(Account, source.account_id)
    # Sent messages supply conversation context, not new incoming requests.
    if source.source_type == "mail" and source.meta.get("direction") == "outgoing":
        return "ANALYZED"
    if model is None:
        from integrations.model import configured

        model = configured(db, source, account)
    if model.external and not account.settings.get("external_ai"):
        raise PermissionError("Externe Verarbeitung gesperrt")
    if model.external:
        raise PermissionError("Kein kostenbegrenzter Live-Modelladapter eingerichtet")
    result = Extraction.model_validate(
        model.extract(source.text, source.received_at, account.context)
    )
    candidates = []
    for c in result.candidates:
        if c.evidence not in source.text or c.title not in c.evidence:
            return "NEEDS_REVIEW"
        if c.start and timestamp(c.evidence, source.received_at) != c.start:
            return "NEEDS_REVIEW"
        if (source.source_type in {"chat", "voice"} and c.kind == "event"
                and MISSED_ATTENDANCE.search(c.evidence)):
            # Keep independent invitations in the same message, with their own dates.
            clauses = re.split(r"(?<=[!?])\s+|(?<=[^\d]\.)\s+|;|,\s*(?=aber\b)", c.evidence, flags=re.I)
            for clause in clauses:
                if clause.strip() and not MISSED_ATTENDANCE.search(clause):
                    remaining = LocalModel().extract(clause, source.received_at, account.context)
                    candidates.extend(candidate.model_dump() for candidate in remaining.candidates)
            continue
        candidates.append(c.model_dump())
    from .followup import appointment_suggestion, appointment_title, commitment, due_day, personal_call, visit_day

    if source.source_type in {"chat", "voice", "manual"}:
        for index, c in enumerate(candidates):
            call_day = personal_call(c["evidence"], source.received_at) if source.meta.get("direction") == "outgoing" else None
            visit = visit_day(c["evidence"], source.received_at, source.meta.get("direction"), source.meta.get("group"))
            if visit or call_day:
                title = "Anruf" + (" · " + source.meta["thread_title"] if source.meta.get("thread_title") else "")
                if visit:
                    title = "Besuch von " + (source.meta.get("sender") or "einem Kontakt")
                    call_day = visit
                time_match = re.search(r"\bum\s+([01]?\d|2[0-3])(?::([0-5]\d))?(?:\s*Uhr)?\b", c["evidence"], re.I)
                start = call_day
                if time_match:
                    start = datetime.fromisoformat(call_day).replace(hour=int(time_match[1]), minute=int(time_match[2] or 0), tzinfo=ZONE).isoformat()
                record(db, Event, source, {"title": title, "start": start, "end": None, "status": "confirmed", "all_day": not time_match, "evidence": c["evidence"]}, "confirmed_local", ("visit-" if visit else "call-") + str(index))
                c.update(kind="fact", title=title)
                continue
            if source.source_type in {"chat", "voice"} and c["kind"] in {"question", "fact"}:
                line = c["evidence"]
                invitation = re.search(r"\b(?:lass(?:t|en)?(?: uns)?|sehen wir uns|wollen wir|können wir|passt dir|passt es dir)\b", line, re.I)
                activity = re.search(r"treff|vorbei|besuch|telefon|essen gehen|\bbib\b|\bbibliothek\b|sehen wir uns", line, re.I)
                if invitation and activity and appointment_suggestion(line, source.received_at)["start"]:
                    c.update(kind="event", status="proposed")
            if source.source_type in {"chat", "voice"} and c["kind"] == "event":
                c["title"] = appointment_title(c["evidence"], source.meta.get("thread_title"), source.meta.get("group"))
            if commitment(c["evidence"]):
                owner = source.meta.get("direction") == "outgoing"
                c.update(
                    kind="task" if owner else "fact",
                    start=due_day(c["evidence"], source.received_at) if owner else None,
                    status="proposed",
                )
                if owner:
                    c["title"] = "Rückmeldung" + (
                        " im Chat " + source.meta["thread_title"]
                        if source.meta.get("thread_title")
                        else ""
                    )
    record(
        db,
        Fact,
        source,
        {
            "candidates": candidates,
            "priority": result.priority,
            "model": model.name,
            "prompt": "B-v1",
            "revision": source.revision,
        },
    )
    from integrations.invitations import materialize

    invitations = materialize(db, source)
    from .routing import confirmed_mail

    deterministic_event = not invitations and confirmed_mail(db, source, account)
    if source.source_type == "mail":
        from .mail_triage import academic_notice, booking, eligible
        academic_notice(db, source)
        deterministic_event = deterministic_event or booking(db, source)
        candidates = [c for c in candidates if eligible(source, c)]
        if deterministic_event:
            candidates = []
    has_proposal = False
    for index, c in enumerate(candidates):
        if c["kind"] == "event" and not invitations and not deterministic_event:
            if source.source_type == "mail":
                if has_proposal or (c.get("start") and datetime.fromisoformat(c["start"]).timestamp() < datetime.now().timestamp()):
                    continue
                has_proposal = True
            simulated = (
                c["status"] == "confirmed"
                and c["start"]
                and source.source_type == "fixture-mail"
                and len(candidates) == 1
            )
            record(
                db,
                Event if simulated else Approval,
                source,
                c,
                "simulated" if simulated else "pending",
                str(index),
            )
        if c["kind"] in {"task", "deadline"}:
            from .db import Task

            from integrations.academic_links import canonical_deadline

            if canonical_deadline(db, source, account, c["start"]):
                continue
            task = db.get(Task, key(source.id, "tasks", str(index)))
            record(
                db,
                Task,
                source,
                {
                    "title": c["title"],
                    "due": c["start"],
                    "priority": result.priority,
                    "evidence": c["evidence"],
                },
                task.status if task else "open",
                str(index),
            )
    from .business import prepare

    prepare(db, source, account, candidates, result.priority)
    return (
        "NEEDS_REVIEW"
        if (has_proposal or invitations or (source.source_type != "mail" and any(c["kind"] == "event" for c in candidates)))
        and source.source_type != "fixture-mail"
        else "ANALYZED"
    )
