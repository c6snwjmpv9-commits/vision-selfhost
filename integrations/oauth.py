import base64, hashlib, json, os, re, secrets
from urllib.parse import urlencode
import httpx
from cryptography.fernet import Fernet
from backend.db import Secret, key, utc


def endpoints(provider, tenant=None):
    if provider in {"gmail", "google-calendar"}:
        scope = "https://www.googleapis.com/auth/" + (
            "gmail.readonly"
            if provider == "gmail"
            else "calendar.events.owned https://www.googleapis.com/auth/calendar.events.readonly https://www.googleapis.com/auth/calendar.freebusy"
        )
        return (
            "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token",
            "GOOGLE",
            scope,
        )
    tenant = tenant or os.environ["MICROSOFT_TENANT"]
    if provider != "graph" or not re.fullmatch(r"[a-zA-Z0-9.-]+", tenant):
        raise ValueError("Provider")
    base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/"
    return base + "authorize", base + "token", "MICROSOFT", "offline_access Mail.Read"


def credentials(db, account):
    vendor = "MICROSOFT" if account.provider == "graph" else "GOOGLE"
    stored = db.get(Secret, key(account.id, "oauth-client")) if db is not None else None
    if stored:
        return unseal(stored.payload["cipher"])
    return {"id": os.getenv(vendor + "_OAUTH_CLIENT_ID"), "secret": os.getenv(vendor + "_OAUTH_CLIENT_SECRET"),
            "tenant": os.getenv("MICROSOFT_TENANT")}


def available(db, account):
    if account.provider not in {"gmail", "google-calendar", "graph"} or not os.getenv("TOKEN_ENCRYPTION_KEY") or not os.getenv("APP_BASE_URL"):
        return False
    config = credentials(db, account)
    return bool(config["id"] and config["secret"] and (account.provider != "graph" or config["tenant"]))


def seal(data):
    return (
        Fernet(os.environ["TOKEN_ENCRYPTION_KEY"])
        .encrypt(json.dumps(data).encode())
        .decode()
    )


def unseal(data):
    return json.loads(Fernet(os.environ["TOKEN_ENCRYPTION_KEY"]).decrypt(data.encode()))


def save(db, account, slot, data):
    sid = key(account.id, slot)
    row = db.get(Secret, sid)
    if row is None:
        row = Secret(id=sid, account_id=account.id, status="stored")
        db.add(row)
    row.payload = {"cipher": seal(data)}


def redirect():
    return os.environ["APP_BASE_URL"].rstrip("/") + "/oauth/callback"


def start(db, account):
    config = credentials(db, account)
    authorize, _, vendor, scope = endpoints(account.provider, config["tenant"])
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    save(
        db,
        account,
        "oauth-state",
        {"state": state, "expires": utc() + 600, "verifier": verifier},
    )
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    args = dict(
        client_id=config["id"],
        redirect_uri=redirect(),
        response_type="code",
        scope=scope,
        state=account.id + "." + state,
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    if email := account.settings.get("email"):
        args["login_hint"] = email
        if vendor == "MICROSOFT":
            args["scope"] += " User.Read"
    if vendor == "GOOGLE":
        args.update(access_type="offline", prompt="consent")
    return authorize + "?" + urlencode(args)


def exchange(db, account, args, old=None):
    config = credentials(db, account)
    _, url, vendor, _ = endpoints(account.provider, config["tenant"])
    args.update(
        client_id=config["id"],
        client_secret=config["secret"],
    )
    res = httpx.post(url, data=args, timeout=20)
    if not res.is_success:
        raise ValueError("OAuth-Anmeldung erforderlich")
    data = res.json()
    tokens = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or (old or {}).get("refresh_token"),
        "expires": utc() + int(data["expires_in"]),
    }
    save(db, account, "tokens", tokens)
    return tokens


def finish(db, account, state, code):
    row = db.get(Secret, key(account.id, "oauth-state"), with_for_update=True)
    if not row:
        raise ValueError("OAuth-State fehlt")
    data = unseal(row.payload["cipher"])
    if data["expires"] < utc() or not secrets.compare_digest(data["state"], state):
        raise ValueError("OAuth-State ungültig")
    tokens = exchange(
        db,
        account,
        dict(
            grant_type="authorization_code",
            code=code,
            redirect_uri=redirect(),
            code_verifier=data["verifier"],
        ),
    )
    if email := account.settings.get("email"):
        google = account.provider == "gmail"
        url = (
            "https://gmail.googleapis.com/gmail/v1/users/me/profile"
            if google
            else "https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName"
        )
        profile = httpx.get(
            url,
            headers={"Authorization": "Bearer " + tokens["access_token"]},
            timeout=20,
        )
        if not profile.is_success:
            raise ValueError("Kontoprüfung fehlgeschlagen")
        fields = ("emailAddress",) if google else ("mail", "userPrincipalName")
        if email.casefold() not in {
            str(profile.json().get(k) or "").casefold() for k in fields
        }:
            raise ValueError("Abweichendes Postfach")
    db.delete(row)


def client(db, account):
    # Commit a rotated refresh token even if a later sync page fails.
    from sqlalchemy.orm import Session

    with Session(db.bind) as vault, vault.begin():
        row = vault.get(Secret, key(account.id, "tokens"), with_for_update=True)
        if not row:
            raise ValueError("Anmeldung erforderlich")
        data = unseal(row.payload["cipher"])
        if data["expires"] < utc() + 60:
            data = exchange(
                vault,
                account,
                dict(grant_type="refresh_token", refresh_token=data["refresh_token"]),
                data,
            )
    return httpx.Client(
        timeout=20, headers={"Authorization": "Bearer " + data["access_token"]}
    )
