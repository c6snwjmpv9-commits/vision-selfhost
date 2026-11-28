from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field
from starlette.concurrency import run_in_threadpool
from .db import Account, Session, Source, key
from .queue import capture
from integrations import chats, speech


class Message(BaseModel):
    delivery_id: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=32000)
    sender: str = Field(max_length=160)
    received_at: AwareDatetime
    kind: Literal["chat", "voice"]
    direction: Literal["outgoing", "incoming", "unknown"]


class Batch(BaseModel):
    account_id: str = Field(min_length=1, max_length=100)
    thread_title: str = Field(min_length=1, max_length=160)
    messages: list[Message] = Field(min_length=1, max_length=5000)


async def read(request, limit):
    data = bytearray()
    async for block in request.stream():
        if len(data) + len(block) > limit:
            raise HTTPException(413, "Datei zu groß.")
        data.extend(block)
    return bytes(data)


def routes(auth):
    router = APIRouter(prefix="/v1/chat", dependencies=[Depends(auth)])

    @router.post("/preview")
    async def preview(request: Request):
        try:
            return await run_in_threadpool(
                chats.preview, await read(request, chats.MAX_EXPORT)
            )
        except (ValueError, UnicodeError) as error:
            raise HTTPException(422, str(error)) from None

    @router.post("/transcribe")
    async def transcribe(request: Request, attachment: str | None = None):
        import subprocess

        try:
            data = await read(request, chats.MAX_EXPORT if attachment else speech.LIMIT)
            if attachment:
                data = await run_in_threadpool(chats.audio_bytes, data, attachment)
            return {"text": await run_in_threadpool(speech.transcribe, data)}
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except (RuntimeError, FileNotFoundError, subprocess.TimeoutExpired):
            raise HTTPException(
                503, "Lokale Spracherkennung nicht verfügbar oder ausgelastet."
            ) from None

    class Check(BaseModel):
        ids: list[str] = Field(min_length=1, max_length=5000)

    @router.post("/status")
    def check(request: Check):
        from sqlalchemy import select

        with Session() as db:
            # Split large inputs for SQLite installations with a small bind limit.
            statuses = []
            for start in range(0, len(request.ids), 500):
                statuses.extend(
                    db.scalars(
                        select(Source.status).where(
                            Source.id.in_(request.ids[start : start + 500])
                        )
                    )
                )
            return {
                "pending": sum(s in {"RECEIVED", "FAILED_RETRYABLE"} for s in statuses),
                "failed": sum(s == "FAILED_FINAL" for s in statuses),
            }

    @router.post("/import")
    def save(batch: Batch):
        with Session.begin() as db:
            if not db.get(Account, batch.account_id):
                raise HTTPException(404)
            ids = []
            for m in batch.messages:
                source = capture(
                    db,
                    batch.account_id,
                    m.kind,
                    key(batch.thread_title, m.delivery_id),
                    m.text,
                    m.received_at.timestamp(),
                    {
                        "sender": m.sender,
                        "thread": key(batch.thread_title),
                        "thread_title": batch.thread_title,
                        "direction": m.direction,
                    },
                )
                ids.append(source.id)
        return {"accepted": len(batch.messages), "ids": ids}

    return router
