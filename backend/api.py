import os, secrets
from typing import Annotated, Literal
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from .db import Account, Approval, Case, Draft, Event, Session, Task, utc
from .queue import capture

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    # Provider secrets and private feed URLs must never appear in error responses.
    return JSONResponse(status_code=422, content={"detail": "Eingabedaten prüfen."})


def auth(request: Request, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    from .authentication import is_owner

    if credentials.credentials == COOKIE_MARKER and remembered(request):
        return
    if not is_owner(credentials.credentials):
        raise HTTPException(403)


from .chat_api import routes as chat_routes

app.include_router(chat_routes(auth))
from .whatsapp_link import routes as whatsapp_device_routes

app.include_router(whatsapp_device_routes(auth))
from .mobile_reminders import routes as mobile_reminder_routes

app.include_router(mobile_reminder_routes(auth))
from .passwords import router as password_routes, logout, COOKIE_MARKER, COOKIE, cookie_id, remembered

app.include_router(password_routes)


@app.post("/auth/logout")
def close_session(
    request: Request, response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
):
    if credentials.credentials == COOKIE_MARKER:
        from .db import RememberedSession
        from sqlalchemy import delete
        value = request.cookies.get(COOKIE)
        if value and os.getenv("APP_AUTH_MODE") == "password":
            with Session.begin() as db:
                db.execute(delete(RememberedSession).where(RememberedSession.id == cookie_id(value)))
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    else:
        logout(credentials.credentials)
    return {"closed": True}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    with Session() as db:
        db.execute(select(Account.id).limit(1))
    return {"status": "ready"}


class Capture(BaseModel):
    account_id: str = Field(max_length=100)
    delivery_id: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=32000)


@app.post("/v1/capture", dependencies=[Depends(auth)])
def add(data: Capture):
    with Session.begin() as db:
        if db.get(Account, data.account_id) is None:
            raise HTTPException(404)
        s = capture(db, data.account_id, "manual", data.delivery_id, data.text, utc())
        return {"id": s.id, "status": s.status}


from typing import Literal
from sqlalchemy.exc import IntegrityError


from datetime import date


class Dictation(BaseModel):
    delivery_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=2000)
    kind: Literal["task", "event"]
    day: date | None = None
    clock: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


@app.post("/v1/dictation", dependencies=[Depends(auth)])
def dictation(data: Dictation):
    from .queue import record
    if not data.text.strip() or (data.kind == "event" and not data.day):
        raise HTTPException(422, "Text und bei Terminen ein Datum erforderlich.")
    with Session.begin() as db:
        if not db.get(Account, "Privat"):
            raise HTTPException(409, "Privater Bereich fehlt.")
        source = capture(db, "Privat", "dictation", data.delivery_id, data.text.strip(), utc(), {"sender":"Ich"})
        day = data.day.isoformat() if data.day else None
        if data.kind == "event":
            start = datetime.fromisoformat(day + "T" + data.clock).replace(tzinfo=ZoneInfo("Europe/Berlin")).isoformat() if data.clock else day
            row = record(db, Event, source, {"title":source.text, "start":start, "all_day":not data.clock, "status":"confirmed"}, "confirmed_local", "owner")
        else:
            row = record(db, Task, source, {"title":source.text, "due":day, "priority":"normal"}, "open", "owner")
        return {"id":row.id}


class IsisFeed(BaseModel):
    url: str = Field(min_length=10, max_length=4096)


@app.post("/v1/accounts/isis", dependencies=[Depends(auth)])
def connect_isis(data: IsisFeed):
    return connect_university_feed("isis", data.url)


@app.post("/v1/accounts/moses", dependencies=[Depends(auth)])
def connect_moses(data: IsisFeed):
    return connect_university_feed("moses", data.url)


def university_account(db, provider):
    identity = provider + "-tu-berlin"
    account = db.get(Account, identity, with_for_update=True)
    if not account:
        account = Account(id=identity, context="university", provider=provider, settings={})
        db.add(account)
        db.flush()
    if account.provider != provider or account.context != "university":
        raise HTTPException(409, "Konto-ID bereits belegt.")
    return account


def connect_university_feed(provider, url):
    import httpx
    from integrations import isis, oauth

    try:
        content = isis.feed(url, provider)
        with Session.begin() as db:
            account = university_account(db, provider)
            count = isis.ingest(db, account, content)
            oauth.save(db, account, provider + "-url", {"url": url})
            account.settings = {**account.settings, "read_enabled": True, "last_success": utc(), "sync_error": None}
    except (ValueError, httpx.HTTPError, UnicodeError):
        raise HTTPException(422, "Kalenderfeed konnte nicht gelesen werden. Bitte die private Export-URL prüfen.") from None
    return {"count": count}


class Mailbox(BaseModel):
    email: str = Field(
        min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    provider: Literal["gmail", "graph"]
    context: Literal["private", "business", "work", "university"]


@app.post("/v1/accounts/mailbox", dependencies=[Depends(auth)])
def register_mailbox(data: Mailbox):
    email = data.email.strip().casefold()
    identity = key("mailbox", data.provider, email)[:32]
    try:
        with Session.begin() as db:
            if db.get(Account, identity):
                raise HTTPException(409, "Postfach bereits vorhanden.")
            db.add(
                Account(
                    id=identity,
                    provider=data.provider,
                    context=data.context,
                    settings={
                        "email": email,
                        "read_enabled": False,
                        "auto_calendar": False,
                        "external_ai": False,
                    },
                )
            )
    except IntegrityError:
        raise HTTPException(409, "Postfach bereits vorhanden.") from None
    return {"id": identity, "read_enabled": False}


from pydantic import SecretStr


class OAuthClient(BaseModel):
    client_id: str = Field(min_length=1, max_length=512)
    client_secret: SecretStr = Field(min_length=1, max_length=2048)
    tenant: str = Field(default="common", pattern=r"^[a-zA-Z0-9.-]{1,160}$")


@app.put("/v1/accounts/{identity}/oauth-client", dependencies=[Depends(auth)])
def configure_oauth(identity: str, data: OAuthClient):
    from integrations import oauth
    with Session.begin() as db:
        account = db.get(Account, identity, with_for_update=True)
        if not account or account.provider not in {"gmail", "graph"}:
            raise HTTPException(404)
        if not os.getenv("TOKEN_ENCRYPTION_KEY") or not os.getenv("APP_BASE_URL"):
            raise HTTPException(409, "Die Installation benötigt einen Tresorschlüssel und eine Basis-URL.")
        if account.settings.get("read_enabled") or oauth.available(db, account):
            raise HTTPException(409, "OAuth-Zugang bereits konfiguriert.")
        oauth.save(db, account, "oauth-client", {"id": data.client_id.strip(), "secret": data.client_secret.get_secret_value(), "tenant": data.tenant})
    return {"configured": True}


@app.post("/v1/accounts/{identity}/disconnect", dependencies=[Depends(auth)])
def disconnect(identity: str):
    from .db import Secret
    with Session.begin() as db:
        account = db.get(Account, identity, with_for_update=True)
        if not account or account.provider not in {"isis", "moses", "gmail", "graph", "slack-reports"}:
            raise HTTPException(404)
        account.settings = {**account.settings, "read_enabled": False, "auto_calendar": False, "sync_error": None}
        for row in db.scalars(select(Secret).where(Secret.account_id == identity)):
            db.delete(row)
    return {"disconnected": True}


class SlackReports(BaseModel):
    token: SecretStr = Field(min_length=12, max_length=4096)
    report_url: str = Field(max_length=1024)


@app.post("/v1/accounts/slack-reports", dependencies=[Depends(auth)])
def connect_slack(data: SlackReports):
    import re
    import httpx
    from urllib.parse import urlsplit, parse_qs
    from integrations import oauth, slack_reports
    try:
        url = urlsplit(data.report_url)
    except ValueError:
        raise HTTPException(422, "Link zur Slack-Botnachricht prüfen.") from None
    host = re.fullmatch(r"([a-z0-9-]+)\.slack\.com", url.netloc)
    path = re.fullmatch(r"/archives/([CG][A-Z0-9]+)/p(\d{10})(\d{6})", url.path)
    if url.scheme != "https" or not host or not path:
        raise HTTPException(422, "Link zur Slack-Botnachricht prüfen.")
    sample = path[2] + "." + path[3]
    thread = parse_qs(url.query).get("thread_ts", [sample])[0]
    if not slack_reports.TS.fullmatch(thread):
        raise HTTPException(422, "Ungültiger Thread.")
    report_url = f"https://{host[1]}.slack.com{url.path}"
    if thread != sample:
        report_url += f"?thread_ts={thread}"
    token = data.token.get_secret_value().strip()
    identity = key("slack-reports", host[1], path[1], thread)
    try:
        with Session.begin() as db:
            account = db.get(Account, identity, with_for_update=True)
            if not account:
                account = Account(id=identity, provider="slack-reports", context="business")
                db.add(account)
            account.settings = {"workspace":host[1], "channel":path[1], "thread":thread, "sample":sample,"report_url":report_url}
            db.flush()
            slack_reports.read(db, account, token, verify=True)
            oauth.save(db, account, "slack-read", {"token":token})
            account.settings = {**account.settings,"read_enabled":True,"last_success":utc(),"next_sync":utc()+3600}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(422, "Slack konnte Bot und Lesezugriff nicht bestätigen. Kanalmitgliedschaft und Freigabe prüfen.") from None
    return {"connected": True}


class Switch(BaseModel):
    enabled: bool


@app.put("/v1/accounts/whatsapp-local", dependencies=[Depends(auth)])
def switch_whatsapp(data: Switch):
    from integrations.whatsapp_local import ROOT
    switch = os.getenv("VISION_WHATSAPP_SWITCH")
    if not switch:
        raise HTTPException(409, "Der lokale WhatsApp-Abgleich benötigt die Mac-Installation.")
    if data.enabled:
        if not (ROOT / "ChatStorage.sqlite").is_file():
            raise HTTPException(409, "Bitte WhatsApp auf diesem Mac öffnen und das eigene Konto verknüpfen.")
        Path(switch).touch(mode=0o600, exist_ok=True)
    else:
        Path(switch).unlink(missing_ok=True)
    return {"enabled": data.enabled}


@app.post("/v1/accounts/{identity}/oauth", dependencies=[Depends(auth)])
def oauth_start(identity: str):
    from integrations import oauth

    with Session.begin() as db:
        account = db.get(Account, identity)
        if not account or not (
            account.settings.get("read_enabled") or account.settings.get("email")
        ):
            raise HTTPException(403)
        if not oauth.available(db, account):
            raise HTTPException(
                409, "OAuth-Zugang für diesen Anbieter noch nicht eingerichtet."
            )
        return {"url": oauth.start(db, account)}


@app.get("/oauth/callback")
def oauth_callback(state: str, code: str):
    from integrations import oauth

    identity, _, nonce = state.rpartition(".")
    with Session.begin() as db:
        account = db.get(Account, identity)
        if not account or not (
            account.settings.get("read_enabled") or account.settings.get("email")
        ):
            raise HTTPException(403)
        try:
            oauth.finish(db, account, nonce, code)
            account.settings = {
                **account.settings,
                "read_enabled": True,
                "next_sync": 0,
            }
        except ValueError:
            raise HTTPException(400, "Anmeldung fehlgeschlagen") from None
    return {"status": "connected"}


from fastapi import Request


@app.post("/v1/import/ics", dependencies=[Depends(auth)])
async def import_ics(account_id: str, request: Request):
    from integrations.isis import LIMIT, ingest

    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > LIMIT:
            raise HTTPException(413)
    with Session.begin() as db:
        account = university_account(db, "moses") if account_id == "moses-tu-berlin" else db.get(Account, account_id)
        if not account or account.context != "university":
            raise HTTPException(403)
        try:
            return {"accepted": ingest(db, account, bytes(data))}
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422, "Ungültige Kalenderdatei") from None


from . import views
from .db import Audit, Notification, Source, key
from datetime import date, datetime
from zoneinfo import ZoneInfo
from .business import codex_prompt


def trusted_read(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
):
    from .authentication import is_owner

    if credentials.credentials == COOKIE_MARKER and remembered(request):
        return
    mcp = os.getenv("HERMES_MCP_TOKEN", "")
    if len(mcp) >= 32 and secrets.compare_digest(
        mcp.encode(), credentials.credentials.encode()
    ):
        return
    if not is_owner(credentials.credentials):
        raise HTTPException(403)


@app.get("/v1/overview", dependencies=[Depends(trusted_read)])
def overview():
    with Session() as db:
        return views.overview(db)


@app.get("/v1/whatsapp-inbox", dependencies=[Depends(auth)])
def whatsapp_inbox():
    from integrations.whatsapp_local import ACTION
    from .db import Source
    with Session() as db:
        rows = db.scalars(select(Source).where(
            Source.source_type.in_(("chat", "voice")),
            Source.meta["thread"].as_string().is_not(None),
        ).order_by(Source.received_at.desc(), Source.id).limit(100))
        return [{"id": row.id, "account_id": row.account_id, "body": row.text,
                 "at": row.received_at, "thread_id": row.meta["thread"],
                 "title": row.meta.get("thread_title") or "Unbenannter Chat",
                 "sender": row.meta.get("sender"), "direction": row.meta.get("direction"),
                 "kind": row.source_type, "actionable": bool(ACTION.search(row.text))} for row in rows]


@app.put("/v1/briefing/muted/{source_id}", dependencies=[Depends(auth)])
def mute_briefing_source(source_id: str):
    from .db import Cursor, Source
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    with Session.begin() as db:
        source = db.get(Source, source_id)
        pref = views.briefing_preference(source) if source else None
        if not pref:
            raise HTTPException(404)
        insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
        db.execute(insert(Cursor).values(id=pref["id"], account_id=source.account_id,
                   status="briefing-muted", payload={"title": pref["title"]}).on_conflict_do_nothing(index_elements=["id"]))
    return {"saved": True}


@app.delete("/v1/briefing/muted/{identity}", dependencies=[Depends(auth)])
def restore_briefing_source(identity: str):
    from .db import Cursor
    from sqlalchemy import delete
    with Session.begin() as db:
        db.execute(delete(Cursor).where(Cursor.id == identity, Cursor.status == "briefing-muted"))
    return {"saved": True}


@app.get("/v1/agenda", dependencies=[Depends(trusted_read)])
def agenda(request: Request):
    with Session() as db:
        events = views.calendar_entries(db)
    try:
        lo, hi = [
            date.fromisoformat(v) if (v := request.query_params.get(k)) else None
            for k in ("from", "to")
        ]
    except ValueError:
        raise HTTPException(422) from None

    def visible(e):
        start = e.get("start")
        if not start:
            return not (lo or hi)
        dt = datetime.fromisoformat(start)
        day = (
            dt.astimezone(ZoneInfo("Europe/Berlin")).date() if dt.tzinfo else dt.date()
        )
        return (not lo or lo <= day) and (not hi or day <= hi)

    return sorted((e for e in events if visible(e)), key=lambda e: e.get("start") or "")


class CalendarEdit(BaseModel):
    title: str = Field(min_length=1, max_length=2000)
    start: str = Field(max_length=40)
    end: str | None = Field(default=None, max_length=40)


    def event_fields(self):
        all_day = len(self.start) == 10
        try:
            parse_time = date.fromisoformat if all_day else datetime.fromisoformat
            start = parse_time(self.start)
            end = parse_time(self.end) if self.end is not None else None
            if not all_day and (start.utcoffset() is None or end is not None and end.utcoffset() is None):
                raise ValueError
            if end is not None and end <= start:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Beginn und Ende prüfen. Das Ende muss nach dem Beginn liegen.") from None
        title = self.title.strip()
        if not title:
            raise HTTPException(422, "Bitte einen Titel eingeben.")
        return {"title": title, "start": start.isoformat(),
                "end": end.isoformat() if end is not None else None, "all_day": all_day}


class CalendarCreate(CalendarEdit):
    delivery_id: str = Field(min_length=1, max_length=128)


@app.post("/v1/agenda", dependencies=[Depends(auth)], status_code=201)
def create_calendar_entry(data: CalendarCreate):
    from .queue import record
    fields = data.event_fields()
    with Session.begin() as db:
        if not db.get(Account, "Privat"):
            raise HTTPException(409, "Privater Bereich fehlt.")
        source_id = key("Privat", "dictation", data.delivery_id)
        identity = key(source_id, "event_links", "owner")
        if not db.get(Event, identity):
            source = capture(db, "Privat", "dictation", data.delivery_id, fields["title"], utc(), {"sender": "Ich"})
            if not db.get(Event, identity):
                record(db, Event, source, {**fields, "status": "confirmed"}, "confirmed_local", "owner")
    return {"id": identity}


@app.patch("/v1/agenda/{identity}", dependencies=[Depends(auth)])
def edit_calendar_entry(identity: str, data: CalendarEdit):
    fields = data.event_fields()
    with Session.begin() as db:
        entry = db.get(Event, identity, with_for_update=True)
        if not entry:
            raise HTTPException(404)
        if entry.status not in views.CALENDAR_STATUSES or entry.payload.get("status") != "confirmed":
            raise HTTPException(409, "Dieser Termin ist nicht mehr bestätigt.")
        entry.payload = {
            **entry.payload,
            "_calendar_edit": fields,
        }
        db.add(Audit(account_id=entry.account_id, source_id=entry.source_id or "",
                     action="edit_calendar_entry", result="updated"))
    return {"status": "updated"}


@app.get("/v1/accounts", dependencies=[Depends(auth)])
@app.get("/v1/sync-status", dependencies=[Depends(auth)])
def accounts():
    with Session() as db:
        return views.accounts(db)


@app.get("/v1/cases/{identity}", dependencies=[Depends(trusted_read)])
def get_case(identity: str):
    with Session() as db:
        case = db.get(Case, identity)
        if not case:
            raise HTTPException(404)
        return {
            **case.payload,
            "account_id": case.account_id,
            "codex_prompt": codex_prompt(case),
        }


@app.post("/v1/tasks/{identity}/reply-draft", dependencies=[Depends(auth)])
def prepare_reply(identity: str):
    from .solutions import suggestion
    from .queue import record
    with Session.begin() as db:
        task = db.get(Task, identity, with_for_update=True)
        if not task:
            raise HTTPException(404)
        source = db.get(Source, task.source_id) if task.source_id else None
        solution = suggestion(task, source)
        if not source or not solution or not solution["reply"]:
            raise HTTPException(409, "Kein Antwortvorschlag verfügbar.")
        slot = "reply-" + task.id
        existing = db.get(Draft, key(source.id, Draft.__tablename__, slot))
        if existing and existing.status != "archived":
            return {"id": existing.id}
        draft = record(db, Draft, source, {
            "title": task.payload["title"], "body": solution["reply"],
            "recipient": solution["recipient"],
        }, "local", slot)
        return {"id": draft.id}


class DraftEdit(BaseModel):
    body: str = Field(min_length=1, max_length=16000)


@app.patch("/v1/drafts/{identity}", dependencies=[Depends(auth)])
def edit_draft(identity: str, data: DraftEdit):
    body = data.body.strip()
    if not body:
        raise HTTPException(422, "Bitte einen Antworttext eingeben.")
    with Session.begin() as db:
        draft = db.get(Draft, identity, with_for_update=True)
        if not draft or draft.status == "archived":
            raise HTTPException(404)
        draft.payload = {**draft.payload, "body": body, "edited": True}
    return {"status": "updated"}


@app.post("/v1/drafts/{identity}/archive", dependencies=[Depends(auth)])
def archive_draft(identity: str):
    with Session.begin() as db:
        draft = db.get(Draft, identity, with_for_update=True)
        if not draft:
            raise HTTPException(404)
        draft.status = "archived"
    return {"status": "archived"}


@app.post("/v1/tasks/{identity}/complete", dependencies=[Depends(trusted_read)])
def complete(identity: str):
    with Session.begin() as db:
        task = db.get(Task, identity, with_for_update=True)
        if not task:
            raise HTTPException(404)
        if task.status != "manual_done":
            task.status = "manual_done"
            db.add(
                Audit(
                    account_id=task.account_id,
                    source_id=task.source_id,
                    action="complete_task",
                    result="manual_done",
                )
            )
            for n in db.scalars(
                select(Notification).where(
                    Notification.source_id == task.source_id,
                    Notification.status == "scheduled",
                )
            ):
                n.status = "inactive"
    return {"status": "manual_done"}


@app.get("/v1/approvals/deferred", dependencies=[Depends(trusted_read)])
def deferred_approvals():
    with Session() as db:
        return views.items(db, Approval, deferred=True)


class DecisionShelf(BaseModel):
    deferred: bool


@app.post("/v1/approvals/{identity}/shelf", dependencies=[Depends(auth)])
def move_decision(identity: str, choice: DecisionShelf):
    with Session.begin() as db:
        a = db.get(Approval, identity, with_for_update=True)
        if not a or a.status not in {"pending", "deferred"}:
            raise HTTPException(409)
        target = "deferred" if choice.deferred else "pending"
        if a.status != target:
            a.status = target
            a.payload = {k: v for k, v in a.payload.items() if k != "_challenge"}
            db.add(Audit(account_id=a.account_id, source_id=a.source_id,
                         action="move_decision", result=target))
    return {"status": target}


@app.post("/v1/approvals/{identity}/challenge", dependencies=[Depends(auth)])
def challenge(identity: str):
    with Session.begin() as db:
        a = db.get(Approval, identity, with_for_update=True)
        if not a or a.status != "pending":
            raise HTTPException(409)
        action = {k: v for k, v in a.payload.items() if k != "_challenge"}
        source_account = db.get(Account, a.account_id)
        route = [
            source_account.settings.get("calendar_account"),
            source_account.settings.get("calendar_id"),
        ]
        nonce = secrets.token_urlsafe(32)
        a.payload = {
            **action,
            "_challenge": {
                "hash": key(nonce, identity, action, route),
                "expires": utc() + 180,
            },
        }
        return {
            "token": nonce,
            "action": action,
            "account_id": a.account_id,
            "destination": route[1] or "Lokaler Vorschlag",
        }


class Confirmation(BaseModel):
    token: str = Field(max_length=256)


@app.post("/v1/approvals/{identity}/confirm", dependencies=[Depends(auth)])
def confirm(identity: str, data: Confirmation):
    with Session.begin() as db:
        a = db.get(Approval, identity, with_for_update=True)
        if not a or a.status != "pending":
            raise HTTPException(409)
        action = dict(a.payload)
        proof = action.pop("_challenge", {})
        source_account = db.get(Account, a.account_id)
        route = [
            source_account.settings.get("calendar_account"),
            source_account.settings.get("calendar_id"),
        ]
        if proof.get("expires", 0) < utc() or not secrets.compare_digest(
            proof.get("hash", ""), key(data.token, identity, action, route)
        ):
            raise HTTPException(403)
        from .routing import enabled
        from .queue import record

        source = db.get(Source, a.source_id)
        schedules_event = (
            action.get("kind") == "event"
            and action.get("status") not in {"cancelled", "changed"}
            and not action.get("recurrence")
        )
        complete_time = action.get("start") and action.get("end")
        if schedules_event and source and source.source_type in {"chat", "voice"} and not complete_time:
            raise HTTPException(422, "Bitte zuerst Beginn und Ende des Termins festlegen.")
        a.payload, a.status = action, "confirmed_local"
        if schedules_event and complete_time:
            record(
                db,
                Event,
                source,
                {
                    **action,
                    "status": "confirmed",
                    "user_approved": True,
                    "approved_revision": source.revision,
                    "approved_calendar_account": route[0],
                    "approved_calendar_id": route[1],
                },
                "candidate" if enabled() else "simulated",
                a.id,
            )
            if source.source_type == "moses":
                from integrations.moses import report_due
                report_due(db, source, action["start"], True)
            a.status = "queued" if enabled() else "confirmed_local"
        db.add(
            Audit(
                account_id=a.account_id,
                source_id=a.source_id,
                action="confirm_proposal",
                result=a.status,
            )
        )
    return {"status": a.status}


@app.post("/v1/approvals/{identity}/reject", dependencies=[Depends(auth)])
def reject(identity: str):
    with Session.begin() as db:
        a = db.get(Approval, identity, with_for_update=True)
        if not a or a.status != "pending":
            raise HTTPException(409)
        a.status = "rejected"
        a.payload = {k: v for k, v in a.payload.items() if k != "_challenge"}
        db.add(
            Audit(
                account_id=a.account_id,
                source_id=a.source_id,
                action="reject_proposal",
                result=a.status,
            )
        )
    return {"status": "rejected"}


@app.post("/v1/hermes/capture", dependencies=[Depends(trusted_read)])
def hermes_capture(data: Capture):
    return add(data)


@app.get("/v1/search", dependencies=[Depends(trusted_read)])
def search(q: str):
    if len(q.strip()) < 3 or len(q) > 200:
        raise HTTPException(422)
    with Session() as db:
        result = db.scalars(
            select(Source).where(Source.text.contains(q, autoescape=True)).limit(20)
        )
        return [
            {"id": s.id, "account_id": s.account_id, "excerpt": s.text[:200]}
            for s in result
        ]


@app.get("/v1/sources/{identity}", dependencies=[Depends(trusted_read)])
def source_evidence(identity: str):
    with Session() as db:
        source = db.get(Source, identity)
        if not source:
            raise HTTPException(404)
        thread = source.meta.get("thread")
        history = []
        if thread:
            query = (
                select(Source)
                .where(
                    Source.account_id == source.account_id,
                    Source.meta["thread"].as_string() == thread,
                    Source.received_at <= source.received_at,
                    Source.id != source.id,
                )
                .order_by(Source.received_at.desc(), Source.id.desc())
                .limit(4)
            )
            earlier = list(reversed(list(db.scalars(query))))
            later = list(
                db.scalars(
                    select(Source)
                    .where(
                        Source.account_id == source.account_id,
                        Source.meta["thread"].as_string() == thread,
                        Source.received_at > source.received_at,
                    )
                    .order_by(Source.received_at, Source.id)
                    .limit(4)
                )
            )
            history = [
                {
                    "sender": row.meta.get("sender"),
                    "text": row.text[:1000],
                    "at": row.received_at,
                }
                for row in earlier + later
            ]
        return {
            "id": source.id,
            "account_id": source.account_id,
            "received_at": source.received_at,
            "source_type": source.source_type,
            "revision": source.revision,
            "history": history,
            "text": source.text,
            "source_url": source.meta.get("source_url"),
        }


@app.get("/v1/metrics", dependencies=[Depends(auth)])
def metrics():
    from .maintenance import metrics as report

    with Session() as db:
        return report(db)


@app.post("/v1/accounts/{identity}/pause-calendar", dependencies=[Depends(auth)])
def pause_calendar(identity: str):
    with Session.begin() as db:
        a = db.get(Account, identity, with_for_update=True)
        if not a:
            raise HTTPException(404)
        a.settings = {**a.settings, "auto_calendar": False}
        db.add(
            Audit(
                account_id=identity, source_id="", action="pause_calendar", result="off"
            )
        )
    return {"auto_calendar": False}


class Correction(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: datetime
    end: datetime


@app.post("/v1/approvals/{identity}/correct", dependencies=[Depends(auth)])
def correct(identity: str, change: Correction):
    if (
        change.start.tzinfo is None
        or change.end.tzinfo is None
        or change.start >= change.end
    ):
        raise HTTPException(422, "Start und Ende mit Zeitzone erforderlich")
    with Session.begin() as db:
        a = db.get(Approval, identity, with_for_update=True)
        if not a or a.status != "pending" or a.payload.get("kind") != "event":
            raise HTTPException(409)
        a.payload = {
            **{k: v for k, v in a.payload.items() if k != "_challenge"},
            "title": change.title,
            "start": change.start.isoformat(),
            "end": change.end.isoformat(),
            "corrected": True,
        }
        db.add(
            Audit(
                account_id=a.account_id,
                source_id=a.source_id,
                action="correct_proposal",
                result="pending",
            )
        )
    return {"status": "pending"}


@app.get("/v1/{collection}", dependencies=[Depends(trusted_read)])
def collection(collection: str, window: Literal["soon", "later", "past"] | None = None):
    tables = {
        "tasks": Task,
        "cases": Case,
        "drafts": Draft,
        "approvals": Approval,
        "notifications": Notification,
    }
    if collection not in tables:
        raise HTTPException(404)
    with Session() as db:
        return [
            {k: v for k, v in r.items() if k != "_challenge"}
            for r in views.items(db, tables[collection], task_window=window)
        ]


@app.post("/v1/accounts/{identity}/sync", dependencies=[Depends(auth)])
def schedule_sync(identity: str):
    with Session.begin() as db:
        a = db.get(Account, identity, with_for_update=True)
        if not a or not a.settings.get("read_enabled"):
            raise HTTPException(403)
        a.settings = {**a.settings, "next_sync": 0}
        return {"status": "queued"}


from pathlib import Path
from fastapi.staticfiles import StaticFiles


from .private_link import install as install_private_link

static = Path(__file__).resolve().parents[1] / "frontend/dist"
install_private_link(app, static)


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    from starlette.responses import JSONResponse
    origin = request.headers.get("origin")
    base = os.getenv("APP_BASE_URL") or str(request.base_url)
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and origin != base.rstrip("/"):
        return JSONResponse({"detail": "Fremder Ursprung nicht zugelassen."}, status_code=403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    if os.getenv("APP_BASE_URL", "").startswith("https://"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


if static.is_dir():
    app.mount("/", StaticFiles(directory=static, html=True), name="dashboard")
