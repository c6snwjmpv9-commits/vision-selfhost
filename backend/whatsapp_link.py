"""Owner-only controls for the optional linked-device service."""
import json
import os
from pathlib import Path
import secrets
import tempfile
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field


def write(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out)
    os.replace(out.name, path)


def read(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def root():
    return Path(os.environ["VISION_WHATSAPP_DIR"])


def current():
    return read(root() / "enabled").get("id", "")


class Pair(BaseModel):
    phone: str = Field(default="", pattern=r"^(?:[1-9][0-9]{6,14})?$")


def routes(auth):
    router = APIRouter(prefix="/v1/whatsapp-device", dependencies=[Depends(auth)])

    @router.get("")
    def status():
        if not os.getenv("VISION_WHATSAPP_DIR"):
            return {"state": "unavailable"}
        device = current()
        if not device:
            return {"state": "off"}
        data = read(root() / device / "status")
        if time.time() - read(root() / "heartbeat").get("at", 0) > 30:
            return {"state": "unreachable"}
        if data.get("state") == "pair" and time.time() > data.get("expires", 0):
            return {"state": "expired"}
        return data or {"state": "starting"}

    @router.post("")
    def start(data: Pair):
        if not os.getenv("VISION_WHATSAPP_DIR"):
            raise HTTPException(409, "Servergerät nicht eingerichtet.")
        home = root()
        if time.time() - read(home / "heartbeat").get("at", 0) > 30:
            raise HTTPException(503, "Kopplungsdienst nicht erreichbar.")
        device = secrets.token_hex(16)
        folder = home / device
        folder.mkdir(mode=0o700)
        write(folder / "request", {"id": device, "phone": data.phone})
        try:
            os.link(folder / "request", home / "enabled")
        except FileExistsError:
            (folder / "request").unlink()
            folder.rmdir()
            raise HTTPException(409, "Gerät bereits angefordert.") from None
        return {"state": "starting"}

    @router.delete("")
    def stop():
        if os.getenv("VISION_WHATSAPP_DIR"):
            (root() / "enabled").unlink(missing_ok=True)
        return {"state": "off"}

    return router
