from sqlalchemy import select
from .db import Account, Approval, Audit, Event, Fact, Job, Source, key, utc


def capture(db, account_id, kind, item_id, text, received, meta=None):
    account = db.get(Account, account_id)
    if account is None:
        raise ValueError("Unbekanntes Konto")
    if kind == "mail":
        from .mail_triage import repair
        text = repair(text)
        meta = {k: repair(v) if k in {"subject", "sender"} and isinstance(v, str) else v for k, v in (meta or {}).items()}
    source_id = key(account_id, kind, item_id)
    # Serialize concurrent deliveries even before the source row exists.
    if db.bind.dialect.name == "postgresql":
        from sqlalchemy import text as sql

        db.execute(
            sql("SELECT pg_advisory_xact_lock(:lock)"),
            {"lock": int(source_id[:15], 16)},
        )
    source = db.get(Source, source_id)
    digest = key(text, meta or {})
    if source and source.content_hash == digest:
        db.add(
            Audit(
                account_id=account_id,
                source_id=source.id,
                action="capture",
                result="duplicate",
            )
        )
        return source
    if source is None:
        source = Source(
            id=source_id,
            account_id=account_id,
            source_type=kind,
            provider_item_id=item_id,
            received_at=received,
            revision=1,
        )
        db.add(source)
    else:
        source.revision += 1
        for e in db.scalars(
            select(Event)
            .where(
                Event.source_id == source.id, Event.status.in_(["candidate", "retry"])
            )
            .with_for_update()
        ):
            e.status = "review"

        for a in db.scalars(
            select(Approval).where(
                Approval.source_id == source.id, Approval.status.in_(["pending", "deferred"])
            )
        ):
            a.status = "superseded"
            a.payload = {k: v for k, v in a.payload.items() if k != "_challenge"}
    source.text, source.content_hash, source.meta, source.status = (
        text,
        digest,
        meta or {},
        "RECEIVED",
    )
    db.flush()
    job_id = key(source.id, source.revision)
    db.add(
        Job(
            id=job_id,
            account_id=account_id,
            source_id=source.id,
            payload={"revision": source.revision},
            status="pending",
        )
    )
    db.add(
        Audit(
            account_id=account_id,
            source_id=source.id,
            action="capture",
            result="received",
        )
    )
    return source


def record(db, model, source, payload, status="open", slot=""):
    rid = key(source.id, model.__tablename__, slot)
    item = db.get(model, rid)
    if item is None:
        item = model(id=rid, account_id=source.account_id, source_id=source.id)
        db.add(item)
    elif model == Approval and item.status == "deferred" and status == "pending":
        status = "deferred"
    elif model == Event and "_calendar_edit" in item.payload:
        payload = {**payload, "_calendar_edit": item.payload["_calendar_edit"]}
    item.payload, item.status = payload, status
    return item


def analyze(db, source):
    if source.source_type in {"dictation", "slack-report"}:
        return "ANALYZED"
    if source.source_type in {"isis", "moses"}:
        from integrations.isis import materialize

        return materialize(db, source)
    if source.source_type != "fixture":
        from .extraction import extract

        return extract(db, source)
    evidence = source.text.strip()
    record(
        db, Fact, source, {"evidence": evidence, "model": "local-stub", "prompt": "v1"}
    )
    if source.source_type == "fixture" and source.meta.get("confirmed"):
        record(
            db,
            Event,
            source,
            {"title": evidence, "start": source.meta["start"]},
            "simulated",
        )
        return "SIMULATED"
    return "NEEDS_REVIEW"


def run_one(session, handler=analyze):
    # Transaction-scoped row lock also releases automatically on process death.
    with session.begin() as db:
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy import text

            db.execute(text("SET LOCAL idle_in_transaction_session_timeout='120s'"))
            db.execute(text("SET LOCAL statement_timeout='120s'"))
        job = db.scalar(
            select(Job)
            .where(
                Job.status.in_(["pending", "FAILED_RETRYABLE"]), Job.available <= utc()
            )
            .order_by(Job.available)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return False
        source = db.get(Source, job.source_id, with_for_update=True)
        if source.revision != job.payload["revision"]:
            job.status = "superseded"
            return True
        job.attempts += 1
        try:
            with db.begin_nested():
                source.status = handler(db, source)
                db.flush()
            job.status = "done"
        except Exception:
            job.status = "FAILED_RETRYABLE" if job.attempts < 5 else "FAILED_FINAL"
            job.available = utc() + min(3600, 2**job.attempts)
            source.status = job.status
        db.add(
            Audit(
                account_id=source.account_id,
                source_id=source.id,
                action="analyze",
                result=source.status,
            )
        )
        log_fields = {
            "event": "job_finished",
            "job_id": job.id,
            "status": job.status,
            "attempt": job.attempts,
        }
    import json, logging

    logging.getLogger("assistant.worker").info(json.dumps(log_fields))
    return True
