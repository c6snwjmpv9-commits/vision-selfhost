"""Read reports from a verified Slack channel and its selected report thread."""
import re
from datetime import datetime, timezone
import httpx
from backend.db import Notification, Secret, key, utc
from backend.queue import capture, record
from .oauth import unseal

TS = re.compile(r"\d{10}\.\d{6}")


def messages(client, method, **params):
    for _ in range(100):
        response = client.get("https://slack.com/api/conversations." + method, params={**params, "limit": 15})
        response.raise_for_status()
        page = response.json()
        if not page.get("ok"):
            raise ValueError("Slack-Lesezugriff für Kanal und Thread prüfen.")
        yield from page["messages"]
        cursor = page.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            if page.get("has_more"):
                raise ValueError("Slack-Seite unvollständig.")
            return
        params["cursor"] = cursor
    raise ValueError("Slack-Abrufumfang überschritten.")


def sender(msg):
    return msg.get("bot_id") or (msg.get("bot_profile") or {}).get("id")


def ingest(db, account, msg):
    stamp = msg.get("ts", "")
    body = (msg.get("text") or "").strip()
    if not TS.fullmatch(stamp) or not body or sender(msg) != account.settings["bot_id"]:
        return
    if msg.get("subtype") in {"message_deleted", "message_changed"}:
        return
    host = account.settings["workspace"]
    channel = account.settings["channel"]
    url = f"https://{host}.slack.com/archives/{channel}/p{stamp.replace('.', '')}"
    source = capture(db, account.id, "slack-report", stamp, body[:32000], float(stamp), {"source_url": url})
    record(db, Notification, source, {"title": "SecurityBot · " + body.splitlines()[0][:180], "source_url": url, "at": float(stamp)}, "delivered", "report")


def read(db, account, token, verify=False):
    cfg = account.settings
    with httpx.Client(headers={"Authorization": "Bearer " + token}, timeout=15) as client:
        oldest = str(max(0, cfg.get("last_success", utc()-7*86400) - 3600))
        replies = list(messages(client, "replies", channel=cfg["channel"], ts=cfg["thread"], oldest=cfg["sample"] if verify else oldest, inclusive="true"))
        if verify:
            bot = next((sender(m) for m in replies if m.get("ts") == cfg["sample"]), None)
            if not bot:
                raise ValueError("Die ausgewählte Nachricht ist keine verifizierbare Bot-Nachricht.")
            account.settings = {**cfg, "bot_id": bot}
        history = messages(client, "history", channel=cfg["channel"], oldest=oldest)
        for msg in history:
            ingest(db, account, msg)
        for msg in replies:
            ingest(db, account, msg)


def sync(db, account):
    secret = db.get(Secret, key(account.id, "slack-read"))
    if not secret:
        raise ValueError("Slack-Lesefreigabe fehlt.")
    read(db, account, unseal(secret.payload["cipher"])["token"])
