"""Read-only API adapters. Cursor advances atomically with page ingestion."""

import base64
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from urllib.parse import urlsplit, quote
import httpx
from backend.db import Cursor, key, utc
from backend.queue import capture

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(html):
    parser = PlainText()
    parser.feed(html)
    return " ".join(parser.parts)


def gmail_item(raw, allow_pdf=False):
    data = raw["raw"]
    if len(data) > 8_000_000:
        raise ValueError("Nachricht zu groß")
    msg = BytesParser(policy=policy.default).parsebytes(
        base64.urlsafe_b64decode(data + "===")
    )
    part = msg.get_body(preferencelist=("plain", "html"))
    body = part.get_content() if part else ""
    if part and part.get_content_type() == "text/html":
        body = plain(body)
    calendars = [
        p.get_content() for p in msg.walk() if p.get_content_type() == "text/calendar"
    ]
    if allow_pdf:
        from .pdf_text import extract

        for attachment in list(msg.iter_attachments())[:3]:
            if attachment.get_content_type() == "application/pdf":
                excerpt = extract(attachment.get_payload(decode=True) or b"")
                if excerpt:
                    body += "\nAnhang (Fremdtext):\n" + excerpt
    meta = {
        "provider_labels": raw.get("labelIds", []),
        "thread": raw.get("threadId"),
        "message_id": str(msg.get("Message-ID", "")),
        "sender": str(msg.get("From", "")),
        "direction": "outgoing" if "SENT" in raw.get("labelIds", []) else "incoming",
        "recipient": str(msg.get("To", "")),
        "subject": str(msg.get("Subject", "")),
        "ics": calendars,
    }
    return raw["id"], body[:32000], float(raw["internalDate"]) / 1000, meta


def get(client, url, params=None):
    result = client.get(url, params=params)
    result.raise_for_status()
    return result.json()


def gmail(client, cursor, now, settings=None):
    cutoff = int(now.timestamp()) - 7 * 86400
    history = cursor.get("history")
    if not history:
        baseline = get(client, GMAIL + "/profile")["historyId"]
        path, params = "/messages", {"q": f"after:{cutoff}", "maxResults": 100}
    else:
        path, params = (
            "/history",
            {"startHistoryId": history, "historyTypes": "messageAdded"},
        )
    while True:
        page = get(client, GMAIL + path, params)
        ids = (
            page.get("messages", [])
            if not history
            else [
                m["message"]
                for row in page.get("history", [])
                for m in row.get("messagesAdded", [])
            ]
        )
        for item in ids:
            yield gmail_item(
                get(
                    client,
                    GMAIL + "/messages/" + quote(item["id"], safe=""),
                    {"format": "raw"},
                ),
                bool((settings or {}).get("pdf_text")),
            )
        if not page.get("nextPageToken"):
            break
        params["pageToken"] = page["nextPageToken"]
    return {"history": page["historyId"] if history else baseline}


def graph(client, cursor, now, settings=None):
    # Old installations stored only the inbox cursor. Preserve it on upgrade.
    positions = {}
    for folder in ("inbox", "sentitems"):
        previous = cursor.get(folder) or (cursor.get("delta") if folder == "inbox" else None)
        positions[folder] = yield from graph_folder(client, folder, previous, now)
    return positions


def graph_folder(client, folder, previous, now):
    path = f"/v1.0/me/mailFolders/{folder}/messages/delta"
    url = previous or "https://graph.microsoft.com" + path
    params = (
        None
        if previous
        else {
            "$filter": "receivedDateTime ge "
            + (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "$select": "id,subject,body,from,receivedDateTime,internetMessageId,conversationId,webLink,hasAttachments,categories,toRecipients",
        }
    )
    while True:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc != "graph.microsoft.com"
            or not parsed.path.startswith("/v1.0/")
        ):
            raise ValueError("Ungültiger Delta-Link")
        page = get(client, url, params)
        for msg in page["value"]:
            if "@removed" in msg:
                continue
            body = msg["body"]
            content = (
                plain(body["content"])
                if body["contentType"].lower() == "html"
                else body["content"]
            )
            calendars = []
            if msg.get("hasAttachments"):
                path = (
                    "https://graph.microsoft.com/v1.0/me/messages/"
                    + quote(msg["id"], safe="")
                    + "/attachments"
                )
                listing = get(
                    client, path, {"$select": "id,name,contentType,size", "$top": 100}
                )
                for att in listing.get("value", []):
                    if att.get("size", 1_000_001) > 1_000_000 or (
                        att.get("contentType", "").lower() != "text/calendar"
                        and not att.get("name", "").lower().endswith(".ics")
                    ):
                        continue
                    full = get(client, path + "/" + quote(att["id"], safe=""))
                    if (
                        full.get("@odata.type") == "#microsoft.graph.fileAttachment"
                        and len(full.get("contentBytes", "")) <= 1_400_000
                    ):
                        calendars.append(
                            base64.b64decode(
                                full["contentBytes"], validate=True
                            ).decode("utf-8", errors="replace")
                        )
            yield (
                msg["id"],
                content[:32000],
                datetime.fromisoformat(msg["receivedDateTime"]).timestamp(),
                {
                    "provider_labels": msg.get("categories", []),
                    "direction": "outgoing" if folder == "sentitems" else "incoming",
                    "recipient": ", ".join(r.get("emailAddress", {}).get("address", "") for r in msg.get("toRecipients", [])),
                    "ics": calendars,
                    "thread": msg.get("conversationId"),
                    "sender": msg.get("from", {})
                    .get("emailAddress", {})
                    .get("address"),
                    "message_id": msg.get("internetMessageId"),
                    "subject": msg.get("subject"),
                    "source_url": msg.get("webLink"),
                },
            )
        if "@odata.nextLink" not in page:
            return page["@odata.deltaLink"]
        url, params = page["@odata.nextLink"], None


def sync(db, account, client):
    cid = key(account.id, "mail-sync")
    row = db.get(Cursor, cid)
    cursor = row.payload["cursor"] if row else {}
    provider = {"gmail": gmail, "graph": graph}[account.provider]
    for attempt in range(2):
        stream = provider(client, cursor, datetime.now(timezone.utc), account.settings)
        try:
            while True:
                identity, text, received, meta = next(stream)
                capture(db, account.id, "mail", identity, text, received, meta)
        except StopIteration as end:
            payload = {"cursor": end.value, "last_success": utc()}
            if row:
                row.payload = payload
            else:
                db.add(
                    Cursor(id=cid, account_id=account.id, payload=payload, status="ok")
                )
            return
        except httpx.HTTPStatusError as err:
            if attempt or not cursor or err.response.status_code not in (404, 410):
                raise
            cursor = {}
