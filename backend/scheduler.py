import os
from datetime import datetime, time
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .db import Account, Audit, Cursor, Notification, Secret, Task, key
from . import views

ZONE = ZoneInfo("Europe/Berlin")


def quiet(now, window):
    start, end = [time.fromisoformat(v) for v in window.split("-")]
    value = now.astimezone(ZONE).time()
    return start <= value < end if start <= end else value >= start or value < end


def deliver(db, now):
    if quiet(now, os.getenv("NOTIFICATION_QUIET_HOURS", "22:00-07:00")):
        return
    ready = [
        n
        for n in db.scalars(
            select(Notification)
            .where(Notification.status == "scheduled")
            .with_for_update(skip_locked=True)
        )
        if n.payload.get("at") is not None and n.payload["at"] <= now.timestamp()
    ]
    ready.sort(key=lambda n: n.payload["at"], reverse=True)
    missing = {
        sid for cursor in db.scalars(select(Cursor).where(Cursor.status == "coverage"))
        for sid in cursor.payload.get("missing", [])
    } if ready else set()
    sources = set()
    for n in ready:
        if n.payload.get("hours") not in (None, 24):
            n.status = "superseded"
            continue
        if n.source_id in missing:
            # Keep it pending so a reappearing entry can still be reminded on time.
            continue
        if n.source_id in sources:
            n.status = "superseded"
            continue
        if len(sources) >= 10:
            break
        sources.add(n.source_id)
        when = n.payload.get("at")
        if when is None or when > now.timestamp():
            continue
        task = db.get(Task, key(n.source_id, "tasks", "")) if n.source_id else None
        if task and (
            task.status in {"confirmed_done", "manual_done", "withdrawn"}
            or (
                n.payload.get("hours")
                and when + n.payload["hours"] * 3600 <= now.timestamp()
            )
        ):
            n.status = "inactive"
        else:
            n.status = "delivered"
            db.add(
                Audit(
                    account_id=n.account_id,
                    source_id=n.source_id or "",
                    action="dashboard_notification",
                    result="delivered",
                )
            )


def brief(db, now):
    if os.getenv("DIGEST_ENABLED") != "true" or quiet(
        now, os.getenv("NOTIFICATION_QUIET_HOURS", "22:00-07:00")
    ):
        return
    local = now.astimezone(ZONE)
    windows = [os.getenv("MORNING_DIGEST_LOCAL_TIME", "08:00")]
    if evening := os.getenv("EVENING_DIGEST_LOCAL_TIME"):
        windows.append(evening)
    account = db.scalar(select(Account).order_by(Account.id).limit(1))
    if not account:
        return
    for window in windows:
        if local.time() < time.fromisoformat(window):
            continue
        identity = key("owner-digest", local.date().isoformat(), window)
        if not db.get(Notification, identity):
            db.add(
                Notification(
                    id=identity,
                    account_id=account.id,
                    source_id=None,
                    payload={
                        "title": "Tagesübersicht",
                        "at": now.timestamp(),
                        "overview": views.overview(db, local.date()),
                    },
                    status="delivered",
                )
            )


def sync_account(db, account):
    from integrations.oauth import client, unseal

    if not account.settings.get("read_enabled"):
        raise ValueError("Quelle deaktiviert")
    if account.provider in {"gmail", "graph"}:
        from integrations.mail import sync

        with client(db, account) as connection:
            sync(db, account, connection)
    elif account.provider == "google-calendar":
        from .routing import read_calendar

        read_calendar(db, account)
    elif account.provider == "slack-reports":
        from integrations.slack_reports import sync
        sync(db, account)
    elif account.provider in {"isis", "moses"}:
        from integrations.isis import feed, ingest

        secret = db.get(Secret, key(account.id, account.provider + "-url"))
        if not secret:
            raise ValueError("Feed fehlt")
        ingest(db, account, feed(unseal(secret.payload["cipher"])["url"], account.provider))
    else:
        raise ValueError("Quelle nicht unterstützt")


def tick(session, now=None):
    now = now or datetime.now(ZONE)
    with session.begin() as db:
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy import text

            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(720511049)")):
                return
        deliver(db, now)
        if not quiet(now, os.getenv("NOTIFICATION_QUIET_HOURS", "22:00-07:00")):
            from .mobile_reminders import deliver as mobile_deliver
            mobile_deliver(db, now)
        brief(db, now)
        ids = list(db.scalars(select(Account.id)))
    for identity in ids:
        with session.begin() as db:
            account = db.scalar(
                select(Account)
                .where(Account.id == identity)
                .with_for_update(skip_locked=True)
            )
            if (
                not account
                or not account.settings.get("read_enabled")
                or account.provider not in {"gmail", "graph", "isis", "moses", "google-calendar", "slack-reports"}
            ):
                continue
            cfg = dict(account.settings)
            if cfg.get("next_sync", 0) > now.timestamp():
                continue
            interval = int(
                os.getenv("ISIS_SYNC_INTERVAL_SECONDS", "2700")
                if account.provider in {"isis", "moses"}
                else os.getenv("MAIL_SYNC_INTERVAL_SECONDS", "300")
            )
            if account.provider == "slack-reports":
                interval = 3600
            try:
                with db.begin_nested():
                    sync_account(db, account)
                cfg.update(sync_error=None, failures=0, last_success=now.timestamp())
            except Exception as error:
                failures = cfg.get("failures", 0) + 1
                cfg.update(sync_error="Quellenzugriff prüfen", failures=failures)
                notice_id = key(
                    account.id, "sync-failure", int(cfg.get("last_success", 0))
                )
                if failures >= 2 and not db.get(Notification, notice_id):
                    db.add(
                        Notification(
                            id=notice_id,
                            account_id=account.id,
                            payload={
                                "title": "Quellenzugriff prüfen",
                                "at": now.timestamp(),
                            },
                            status="scheduled",
                        )
                    )
                interval = min(3600, interval * 2 ** min(failures, 5))
                response = getattr(error, "response", None)
                if response is not None and response.status_code in (429, 503):
                    retry = response.headers.get("Retry-After", "")
                    if retry.isdigit():
                        interval = max(interval, int(retry))
                    elif retry:
                        from email.utils import parsedate_to_datetime

                        try:
                            interval = max(
                                interval,
                                int(
                                    parsedate_to_datetime(retry).timestamp()
                                    - now.timestamp()
                                ),
                            )
                        except (ValueError, TypeError, OverflowError):
                            pass
            account.settings = {**cfg, "next_sync": now.timestamp() + interval}
