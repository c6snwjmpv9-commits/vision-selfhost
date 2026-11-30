"""Read selected actionable text and voice notes from the signed-in Mac client."""
import logging
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path

from backend.db import Account, Cursor, Session, Source, key, utc
from backend.queue import capture
from . import speech

ROOT = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared"
APPLE_EPOCH = 978307200
# Time words alone are common small talk. Look for an action or an invitation.
ACTION = re.compile(
    r"\b(?:[\wäöüß-]*termin(?:e|en)?|treffen|besprechung|abgabe(?:frist)?|frist|aufgabe|prüfung|klausur|rückruf)\b"
    r"|\b(?:lass(?:t)? uns|wollen wir|sehen wir uns|passt (?:es )?dir|kannst du|könntest du)\b"
    r"|\b(?:bring(?:e|st)?|ruf(?:e|st)?|komm(?:e|st|en)?)\b[^.!?\n]{0,80}\b(?:mit|an|vorbei|zu dir|zu mir)\b"
    r"|\b(?:bitte|muss(?:t)?|soll(?:st)?)\b[^.!?\n]{0,80}\b(?:schicken|senden|abgeben|erledigen|einreichen|mitbringen)\b"
    r"|\b(?:ich (?:melde|meld|schreibe|schreib) (?:mich|dir)|verabredet|verschoben|abgesagt)\b",
    re.I,
)
SECRET = re.compile(r"passwort|password|kennwort|zugangsdaten|\bpin\b|\bcode\b|\b\d{6,8}\b", re.I)
QUERY = """SELECT m.z_pk, m.zstanzaid, m.zmessagedate, m.zisfromme, m.zmessagetype,
 m.ztext, c.zpartnername, c.z_pk, c.zsessiontype, m.zpushname, i.zmedialocalpath
 FROM zwamessage m JOIN zwachatsession c ON c.z_pk=m.zchatsession
 LEFT JOIN zwamediaitem i ON i.z_pk=m.zmediaitem
 WHERE c.zarchived = 0 AND c.zsessiontype IN (0,1) AND m.zmessagetype IN (0,3) AND """


def poll(root=ROOT):
    identity = key("Privat", "whatsapp-local")
    with Session() as db:
        cursor = db.get(Cursor, identity)
        state = dict(cursor.payload) if cursor else {}
    last = state.get("last", 0)
    pending = state.get("audio_pending", {})
    since = state.get("since", utc() - 2 * 86400)
    with sqlite3.connect((root / "ChatStorage.sqlite").as_uri()+"?mode=ro", uri=True, timeout=3) as wa:
        # Advance past archived messages too, so unarchiving cannot replay them.
        upper = wa.execute("""SELECT MAX(z_pk) FROM (
            SELECT z_pk FROM zwamessage WHERE z_pk>? AND zmessagedate>=?
            ORDER BY z_pk LIMIT 100)""", (last, since-APPLE_EPOCH)).fetchone()[0] or last
        rows = wa.execute(QUERY + "m.z_pk>? AND m.z_pk<=? AND m.zmessagedate>=? ORDER BY m.z_pk",
                          (last, upper, since-APPLE_EPOCH)).fetchall()
        retry = []
        for pk in list(pending)[:5]:
            if pending[pk] <= utc():
                row = wa.execute(QUERY + "m.z_pk=?", (int(pk),)).fetchone()
                if row:
                    retry.append(row)
                else:
                    pending.pop(pk)
        for pk, stanza, stamp, outgoing, kind, text, chat, cid, group, speaker, path in rows + retry:
            if kind == 3:
                media = (root / "Message" / (path or "")).resolve()
                try:
                    if not media.is_relative_to((root/"Message").resolve()) or not media.is_file():
                        raise FileNotFoundError
                    if media.stat().st_size > speech.LIMIT:
                        raise ValueError
                    text = speech.transcribe(media.read_bytes())
                except (FileNotFoundError, RuntimeError, subprocess.TimeoutExpired):
                    if utc() - (stamp + APPLE_EPOCH) < 7 * 86400:
                        pending.pop(str(pk), None)
                        pending[str(pk)] = utc() + 900
                    else:
                        pending.pop(str(pk), None)
                    continue
                except ValueError:
                    pending.pop(str(pk), None)
                    continue
                pending.pop(str(pk), None)
            if not text or not ACTION.search(text) or SECRET.search(text):
                continue
            source_type = "voice" if kind == 3 else "chat"
            msg_id = stanza or key(cid, pk, stamp)
            if os.getenv("VISION_WHATSAPP_SWITCH") and not Path(os.environ["VISION_WHATSAPP_SWITCH"]).is_file():
                return
            if not wa.execute("SELECT 1 FROM zwachatsession WHERE z_pk=? AND zarchived=0", (cid,)).fetchone():
                continue
            with Session.begin() as db:
                if not db.get(Source, key("Privat", source_type, msg_id)):
                    capture(db, "Privat", source_type, msg_id, text[:32000], stamp+APPLE_EPOCH,
                            {"thread": key("wa",cid), "thread_title":chat, "sender":"Ich" if outgoing else (speaker if group else chat),
                             "direction":"outgoing" if outgoing else "incoming", "group":bool(group)})
    with Session.begin() as db:
        cursor = db.get(Cursor, identity)
        if not cursor:
            cursor = Cursor(id=identity, account_id="Privat", status="whatsapp-local")
            db.add(cursor)
        cursor.payload = {"last":upper, "since":since,
                          "last_success":utc(), "audio_pending":pending}


def main():
    while True:
        try:
            if Path(os.environ["VISION_WHATSAPP_SWITCH"]).is_file():
                poll()
        except Exception as exc:
            logging.warning("WhatsApp-Abgleich fehlgeschlagen (%s)", type(exc).__name__)
        time.sleep(30)


if __name__ == "__main__":
    main()
