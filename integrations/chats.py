"""Preview an explicitly selected German-format WhatsApp export."""

from datetime import datetime
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo
from backend.db import key
from .speech import LIMIT

MAX_EXPORT = 64 * 1024 * 1024
HEADER = re.compile(
    r"^\[?(\d{1,2})[./](\d{1,2})[./](\d{4}|\d{2}),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\]?\s*(?:[-–]\s+)?(.+)$"
)
AUDIO = re.compile(
    r"(?:^|[<:\s])([^<>:\n]*?\.(?:opus|ogg|m4a|aac|mp3|wav|webm))(?=$|[>\s(])", re.I
)


def archive(data):
    try:
        z = ZipFile(BytesIO(data))
    except BadZipFile as err:
        raise ValueError("Ungültiges ZIP-Archiv.") from err
    if len(z.infolist()) > 10000:
        z.close()
        raise ValueError("Zu viele Dateien im Archiv.")
    return z


def files(z):
    result = {}
    for item in z.infolist():
        if item.is_dir() or "__MACOSX/" in item.filename:
            continue
        name = PurePosixPath(item.filename).name
        if name in result:
            raise ValueError("Mehrdeutige Dateinamen im Export.")
        result[name] = item
    return result


def read_item(z, item, limit):
    if item.file_size > limit or item.flag_bits & 1:
        raise ValueError("Datei zu groß oder verschlüsselt.")
    with z.open(item) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Datei zu groß.")
    return data


def audio_bytes(data, name):
    with archive(data) as z:
        item = files(z).get(name)
        if not item or not AUDIO.search(name):
            raise ValueError("Audiodatei fehlt.")
        return read_item(z, item, LIMIT)


def preview(data):
    names = {}
    if data.startswith(b"PK"):
        with archive(data) as z:
            names = files(z)
            texts = [i for n, i in names.items() if n.lower().endswith(".txt")]
            item = names.get("_chat.txt") or (texts[0] if len(texts) == 1 else None)
            if not item:
                raise ValueError("Kein eindeutiger WhatsApp-Chattext im Archiv.")
            data = read_item(z, item, 4 * 1024 * 1024)
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("Chattext zu groß.")
    result = []
    current = None
    for line in (
        data.decode("utf-8-sig")
        .replace("\u200e", "")
        .replace("\u200f", "")
        .splitlines()
    ):
        m = HEADER.match(line)
        if not m:
            if current:
                current["text"] += "\n" + line
            continue
        current = None
        sender, sep, body = m[7].partition(": ")
        if not sep:
            continue
        day, month, year, hour, minute = map(int, m.groups()[:5])
        stamp = datetime(
            year + 2000 if year < 100 else year,
            month,
            day,
            hour,
            minute,
            int(m[6] or 0),
            tzinfo=ZoneInfo("Europe/Berlin"),
        )
        current = dict(sender=sender, text=body, received_at=stamp.isoformat())
        result.append(current)
        if len(result) > 5000:
            raise ValueError("Höchstens 5000 Nachrichten pro Import.")
    if not result:
        raise ValueError(
            "Kein unterstützter Chat gefunden (deutsches Exportdatum erforderlich)."
        )
    seen = {}
    for msg in result:
        raw = msg["text"].strip()
        hit = AUDIO.search(raw)
        name = hit[1].strip() if hit else None
        missing = bool(
            name
            or re.fullmatch(
                r"<?(?:Medien ausgeschlossen|Media omitted|Audio weggelassen|Sprachnachricht weggelassen)>?",
                raw,
                re.I,
            )
        )
        msg["kind"] = (
            "voice"
            if name
            or re.search(r"Audio weggelassen|Sprachnachricht weggelassen", raw, re.I)
            else "chat"
        )
        msg["audio"] = name if name in names else None
        msg["unavailable"] = missing and not msg["audio"]
        fingerprint = key(msg["sender"], msg["received_at"], raw)
        ordinal = seen.get(fingerprint, 0)
        seen[fingerprint] = ordinal + 1
        msg["delivery_id"] = key(fingerprint, ordinal)
    return result
