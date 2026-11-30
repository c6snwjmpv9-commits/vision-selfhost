"""Opt-in linked WhatsApp device on the private server. No messaging commands."""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from threading import Lock, Thread

from backend.whatsapp_link import current, read, root, write


def received_at(timestamp):
    # Linked-device events can carry milliseconds instead of Unix seconds.
    return timestamp / 1000 if timestamp >= 100_000_000_000 else timestamp


def archived(client, chat):
    settings = client.chat_settings.get_chat_settings
    if settings(chat).Archived:
        return True
    # Archive actions and deliveries can use different IDs for the same direct chat.
    if chat.Server == "lid":
        other = client.get_pn_from_lid(chat)
    elif chat.Server == "s.whatsapp.net":
        other = client.get_lid_from_pn(chat)
    else:
        return False
    return bool(other.User and settings(other).Archived)


def ingest(client, event):
    from backend.db import Session, key
    from backend.queue import capture
    from integrations import speech
    from integrations.whatsapp_local import ACTION, SECRET
    info, msg = event.Info, event.Message
    src = info.MessageSource
    if (not info.ID or src.Chat.Server not in {"g.us", "s.whatsapp.net", "lid"}
            or event.IsViewOnce or event.IsViewOnceV2 or event.IsViewOnceV2Extension or event.IsEphemeral
            or archived(client, src.Chat)):
        return
    text = msg.conversation or msg.extendedTextMessage.text
    kind = "chat"
    if msg.HasField("audioMessage") and msg.audioMessage.PTT:
        if not 0 < msg.audioMessage.fileLength <= speech.LIMIT or msg.audioMessage.seconds > speech.SECONDS:
            return
        text = speech.transcribe(client.download_any(msg))
        kind = "voice"
    if not text or SECRET.search(text) or not ACTION.search(text):
        return
    def contact(jid, fallback):
        try:
            entry = client.contact.get_contact(jid)
            return entry.FullName or entry.PushName or fallback
        except Exception:
            return fallback
    sender = "Ich" if src.IsFromMe else contact(src.Sender, info.Pushname or src.Sender.User)
    chat = src.Chat
    if src.IsGroup:
        try:
            title = client.get_group_info(chat).GroupName.Name
        except Exception:
            title = "Gruppenchat"
    else:
        title = contact(chat, chat.User if src.IsFromMe else sender)
    with Session.begin() as db:
        if current() != os.environ["VISION_DEVICE_ID"] or archived(client, chat):
            return
        capture(db, "Privat", kind, info.ID, text[:32000], received_at(info.Timestamp),
                {"thread": key("wa", chat.Server, chat.User), "thread_title": title,
                 "sender": sender, "direction": "outgoing" if src.IsFromMe else "incoming", "group": src.IsGroup})
    return True


def connect(device):
    import segno
    from neonize.client import NewClient
    from neonize.events import ConnectedEv, DisconnectedEv, LoggedOutEv, MessageEv
    folder = root() / device
    client = NewClient(str(folder / "session.sqlite"))
    phone = read(folder / "request").get("phone")
    lock = Lock()
    phone_requested = False
    qr_count = 0

    def status(state, **fields):
        with lock:
            previous = read(folder / "status")
            activity = {k: previous[k] for k in ("last_received", "last_message") if k in previous}
            write(folder / "status", {**activity, "state": state, **fields})

    def code():
        try:
            value = client.PairPhone(phone, True)
            status("pair", code=value, expires=time.time()+90)
        except Exception:
            status("error")

    @client.qr
    def on_qr(_, data):
        nonlocal phone_requested, qr_count
        if phone:
            if not phone_requested:
                phone_requested = True
                Thread(target=code, daemon=True).start()
        else:
            qr_count += 1
            matrix = segno.make_qr(data).matrix
            status("pair", qr=["".join(str(cell) for cell in row) for row in matrix],
                   expires=time.time()+(60 if qr_count == 1 else 20))

    @client.event(ConnectedEv)
    def connected(*_):
        status("connected")

    @client.event(DisconnectedEv)
    def disconnected(*_):
        status("disconnected")

    @client.event(LoggedOutEv)
    def logged_out(*_):
        status("expired")

    queue_file = folder / "pending.sqlite"
    with closing(sqlite3.connect(queue_file)) as queue:
        queue.execute("CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, event BLOB, attempts INTEGER, due REAL)")
        queue.commit()

    @client.event(MessageEv)
    def message(_, event):
        if current() != device:
            return
        from integrations.whatsapp_local import ACTION, SECRET
        info, msg = event.Info, event.Message
        if (event.IsEphemeral or event.IsViewOnce or event.IsViewOnceV2 or event.IsViewOnceV2Extension
                or info.MessageSource.Chat.Server not in {"g.us", "lid", "s.whatsapp.net"} or not info.ID):
            return
        try:
            if archived(client, info.MessageSource.Chat):
                return
        except Exception:
            status("connected", message_error=True)
            return
        status("connected", last_received=int(time.time()))
        text = msg.conversation or msg.extendedTextMessage.text
        voice = msg.HasField("audioMessage") and msg.audioMessage.PTT
        if not voice and (not text or not ACTION.search(text) or SECRET.search(text)):
            return
        if event.ByteSize() > 512_000:
            return
        try:
            with closing(sqlite3.connect(queue_file, timeout=10)) as queue, queue:
                queue.execute("INSERT OR IGNORE INTO pending VALUES(?,?,0,0)", (info.ID, event.SerializeToString()))
        except sqlite3.Error:
            status("connected", message_error=True)

    def process():
        while current() == device:
            with closing(sqlite3.connect(queue_file, timeout=10)) as queue, queue:
                row = queue.execute("SELECT id,event,attempts FROM pending WHERE due<=? ORDER BY due,rowid LIMIT 1", (time.time(),)).fetchone()
            if not row:
                time.sleep(1)
                continue
            identity, blob, attempts = row
            try:
                captured = ingest(client, MessageEv.FromString(blob))
            except Exception:
                status("connected" if client.connected else "disconnected", message_error=True)
                with closing(sqlite3.connect(queue_file, timeout=10)) as queue, queue:
                    if attempts >= 12:
                        queue.execute("DELETE FROM pending WHERE id=?", (identity,))
                    else:
                        queue.execute("UPDATE pending SET attempts=attempts+1,due=? WHERE id=?",
                                      (time.time()+min(3600, 15*2**attempts), identity))
            else:
                with closing(sqlite3.connect(queue_file, timeout=10)) as queue, queue:
                    queue.execute("DELETE FROM pending WHERE id=?", (identity,))
                if captured:
                    status("connected" if client.connected else "disconnected", last_message=int(time.time()))

    Thread(target=process, daemon=True).start()
    client.connect()


def supervise():
    home = root()
    child = None
    active = ""
    retry = 0
    while True:
        wanted = current()
        if wanted != active:
            if child is not None and child.poll() is None:
                child.kill()
                child.wait()
            child, active, retry = None, wanted, 0
        # Remove revoked sessions after the native client has exited. A new
        # request directory can briefly exist before its enabled link is installed.
        for folder in home.iterdir():
            if (re.fullmatch(r"[0-9a-f]{32}", folder.name) and folder.name != wanted
                    and folder.is_dir() and time.time()-folder.stat().st_mtime > 5 and current() != folder.name):
                shutil.rmtree(folder)
        if active and (child is None or child.poll() is not None) and time.monotonic() >= retry:
            folder = home / active
            previous = read(folder / "status").get("state")
            if previous in {"pair","expired","error"}:
                write(folder / "status", {"state":"expired"})
            else:
                write(folder / "status", {"state":"starting"})
                child = subprocess.Popen([sys.executable, "-m", "integrations.whatsapp_server", active],
                                         env={**os.environ, "VISION_DEVICE_ID":active},
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            retry = time.monotonic()+10
        write(home / "heartbeat", {"at":time.time()})
        time.sleep(2)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        connect(sys.argv[1])
    else:
        supervise()
