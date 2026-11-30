"""Opt-in Web Push. The push service receives an empty notification payload."""
import base64
from datetime import datetime, timedelta
import hashlib
import hmac
import os
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Depends, HTTPException
import httpx
import jwt
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import views
from .db import Account, Secret, Session, Task, key
from integrations.oauth import seal, unseal

ZONE = ZoneInfo("Europe/Berlin")


def credentials():
    # Domain separation gives each installation a stable, dedicated VAPID key.
    seed = hmac.digest(os.environ["TOKEN_ENCRYPTION_KEY"].encode(), b"vision.webpush.v1", hashlib.sha256)
    order = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
    signing = ec.derive_private_key(1 + int.from_bytes(seed, "big") % (order-1), ec.SECP256R1())
    public = signing.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return signing, base64.urlsafe_b64encode(public).decode().rstrip("=")


class Device(BaseModel):
    endpoint: str = Field(min_length=20, max_length=4096)


def provider(endpoint):
    url = urlsplit(endpoint)
    host = url.netloc
    allowed = (host in {"web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com"}
               or re.fullmatch(r"[a-z0-9-]+\.push\.apple\.com", host))
    if url.scheme != "https" or not allowed or not url.path.strip("/") or url.fragment:
        raise ValueError("Push-Anbieter nicht unterstützt.")
    return "https://" + host


def send(endpoint):
    origin = provider(endpoint)
    signing, public = credentials()
    claims = {"aud": origin, "exp": int(datetime.now().timestamp())+3600,
              "sub": os.environ["APP_BASE_URL"]}
    token = jwt.encode(claims, signing, algorithm="ES256")
    return httpx.post(endpoint, content=b"", headers={
        "TTL": "600", "Urgency": "normal", "Topic": "vision-reminder",
        "Authorization": f"vapid t={token}, k={public}",
    }, timeout=6, follow_redirects=False)


def routes(auth):
    router = APIRouter(prefix="/v1/mobile-reminders", dependencies=[Depends(auth)])

    @router.get("")
    def config():
        if not os.getenv("TOKEN_ENCRYPTION_KEY") or not os.getenv("APP_BASE_URL", "").startswith("https://"):
            return {"enabled": False}
        return {"enabled": True, "key": credentials()[1]}

    @router.post("")
    def register(device: Device):
        if not config()["enabled"]:
            raise HTTPException(409, "HTTPS und Tresor einrichten.")
        try:
            response = send(device.endpoint)
            response.raise_for_status()
        except (ValueError, httpx.HTTPError):
            raise HTTPException(422, "Der Push-Dienst hat die Testzustellung nicht bestätigt.") from None
        with Session.begin() as db:
            if not db.get(Account, "Privat"):
                raise HTTPException(409, "Privater Bereich fehlt.")
            identity = key("webpush", device.endpoint)
            if not db.get(Secret, identity):
                db.add(Secret(id=identity, account_id="Privat", status="webpush",
                              payload={"cipher":seal({"endpoint":device.endpoint}), "seen":{}}))
        return {"registered": True}

    @router.delete("")
    def remove(device: Device):
        with Session.begin() as db:
            row = db.get(Secret, key("webpush", device.endpoint))
            if row:
                db.delete(row)
        return {"registered":False}

    return router


def reminders(db, now):
    university = set(db.scalars(select(views.Account.id).where(views.Account.context == "university")))
    important = re.compile(r"prüfungs|klausur|prüfung|praktikum|labor|protokoll|abgabe|hausaufgabe|übungsblatt", re.I)
    events = [(e, "start", 60) for e in views.calendar_entries(db)
              if not e.get("point") and (e["account_id"] not in university or important.search(e.get("title",""))) and (not re.search(r"tutori(?:um|al)", e.get("title",""), re.I) or re.search(r"prüfungsvorbereitung|klausurvorbereitung|probeklausur", e.get("title",""), re.I))]
    tasks = [(t, "due", 1440) for t in views.items(db, Task, now=now) if (t["status"] == "open" or (t["status"] == "unknown" and t.get("deadline_verified"))) and not t.get("coverage_uncertain")]
    found = {}
    for row, field, minutes in events + tasks:
        raw = row.get(field)
        if not raw:
            continue
        try:
            when = datetime.fromisoformat(raw)
        except (ValueError, TypeError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=ZONE)
        if len(raw) == 10:
            begin = when.replace(hour=8)
            end = when + timedelta(days=1)
        else:
            begin = when - timedelta(minutes=minutes)
            end = when
        if begin <= now < end:
            found[key(row["id"], field, raw)] = end.timestamp()
    return found


def deliver(db, now):
    devices = list(db.scalars(select(Secret).where(Secret.status=="webpush").with_for_update(skip_locked=True)))
    if not devices:
        return
    due = reminders(db, now)
    for row in devices:
        state = dict(row.payload)
        if state.get("retry",0) > now.timestamp():
            continue
        seen = {k:v for k,v in state.get("seen",{}).items() if v > now.timestamp()}
        if not due.keys() - seen.keys():
            continue
        try:
            response = send(unseal(state["cipher"])["endpoint"])
            if response.status_code in (404,410):
                db.delete(row)
                continue
            response.raise_for_status()
        except (ValueError, httpx.HTTPError):
            row.payload = {**state,"retry":now.timestamp()+300}
        else:
            row.payload = {**state,"retry":0,"seen":{**seen,**due}}
