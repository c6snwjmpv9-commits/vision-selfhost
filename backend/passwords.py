"""Single-process password login, scoped to Vision's single-user API."""

from collections import deque
import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Lock
from time import monotonic, time

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete
from pydantic import BaseModel, SecretStr

router = APIRouter(prefix="/auth")
lock = Lock()
failures = deque()
sessions = {}
TTL = 8 * 3600
REMEMBER_TTL = 30 * 86400
COOKIE = "__Host-vision-session"
COOKIE_MARKER = "vision-cookie"


def cookie_id(value):
    return hmac.new(password_hash().encode(), value.encode(), hashlib.sha256).hexdigest()


def remembered(request):
    from .db import RememberedSession, Session
    value = request.cookies.get(COOKIE, "")
    if len(value) != 43 or os.getenv("APP_AUTH_MODE") != "password":
        return False
    with Session() as db:
        row = db.get(RememberedSession, cookie_id(value))
        return bool(row and row.expires > time())


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=32768,
        r=8,
        p=1,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    )


def encode(password):
    salt = secrets.token_bytes(16)
    return "s1:" + salt.hex() + ":" + derive(password, salt).hex()


def valid_session(token):
    digest = hashlib.sha256(token.encode()).digest()
    with lock:
        return sessions.get(digest, 0) > monotonic()


class Login(BaseModel):
    password: SecretStr
    remember: bool = False


def recovery_db():
    uri = Path(os.environ["VISION_PASSWORD_STATE"]).resolve().as_uri() + "?mode=rw"
    return sqlite3.connect(uri, uri=True)


def password_hash():
    if os.getenv("VISION_PASSWORD_STATE"):
        with closing(recovery_db()) as db:
            (saved,) = db.execute("SELECT password_hash FROM owner WHERE id=1").fetchone()
            if saved:
                return saved
    return os.environ["APP_PASSWORD_HASH"]


class Reset(Login):
    code: SecretStr


@router.post("/new-password")
def reset_password(data: Reset):
    if os.getenv("APP_AUTH_MODE") != "password" or not os.getenv("VISION_PASSWORD_STATE"):
        raise HTTPException(404)
    password = data.password.get_secret_value()
    code = data.code.get_secret_value()
    if not 16 <= len(password) <= 128 or password.isspace():
        raise HTTPException(422, "Bitte 16 bis 128 Zeichen wählen.")
    if len(code) != 43:
        raise HTTPException(403)
    digest = hashlib.sha256(code.encode()).hexdigest()
    with lock, closing(recovery_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        match = db.execute("SELECT 1 FROM owner WHERE id=1 AND digest=? AND expires>?", (digest, time())).fetchone()
        if not match:
            raise HTTPException(403, "Einmallink abgelaufen oder bereits verwendet.")
        db.execute("UPDATE owner SET password_hash=?, digest=NULL, expires=NULL WHERE id=1", (encode(password),))
        db.commit()
        sessions.clear()
        failures.clear()
    return {"changed": True}


@router.get("/mode")
def mode(request: Request):
    return {"mode": os.getenv("APP_AUTH_MODE", "bearer"), "remembered": remembered(request)}


@router.post("/login")
def login(data: Login, request: Request, response: Response):
    if os.getenv("APP_AUTH_MODE") != "password":
        raise HTTPException(403)
    password = data.password.get_secret_value()
    if not 1 <= len(password) <= 512:
        raise HTTPException(401)
    with lock:
        now = monotonic()
        while failures and failures[0] <= now - 300:
            failures.popleft()
        if len(failures) >= 6:
            raise HTTPException(429, "Zu viele Versuche. Bitte später erneut anmelden.")
        try:
            scheme, salt, expected = password_hash().split(":")
            valid = scheme == "s1" and secrets.compare_digest(
                derive(password, bytes.fromhex(salt)), bytes.fromhex(expected)
            )
        except (ValueError, KeyError):
            raise HTTPException(
                503, "Passwortanmeldung noch nicht eingerichtet."
            ) from None
        if not valid:
            failures.append(now)
            raise HTTPException(401, "Passwort nicht erkannt.")
        failures.clear()
        for k, expiry in list(sessions.items()):
            if expiry <= now:
                del sessions[k]
        token = secrets.token_urlsafe(32)
        if data.remember:
            from .db import RememberedSession, Session
            with Session.begin() as db:
                db.execute(delete(RememberedSession).where(RememberedSession.expires <= time()))
                old = request.cookies.get(COOKIE)
                if old:
                    db.execute(delete(RememberedSession).where(RememberedSession.id == cookie_id(old)))
                db.add(RememberedSession(id=cookie_id(token), expires=time() + REMEMBER_TTL))
            response.set_cookie(COOKIE, token, max_age=REMEMBER_TTL, httponly=True,
                                secure=True, samesite="strict", path="/")
            return {"session": COOKIE_MARKER}
        sessions[hashlib.sha256(token.encode()).digest()] = now + TTL
        return {"session": token}


def logout(token):
    with lock:
        sessions.pop(hashlib.sha256(token.encode()).digest(), None)
