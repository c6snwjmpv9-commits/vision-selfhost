import argparse
import json
from sqlalchemy import select, func
from .db import Notification, Event, Account, Audit, Cursor, Job, Source, Session, utc


def metrics(db):
    jobs = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    total = db.scalar(select(func.count()).select_from(Source)) or 0
    reviews = (
        db.scalar(
            select(func.count())
            .select_from(Source)
            .where(Source.status == "NEEDS_REVIEW")
        )
        or 0
    )
    applied = (
        db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.status.in_(["applied", "linked"]))
        )
        or 0
    )
    attempted = (
        db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.status.in_(["applied", "linked", "retry", "review"]))
        )
        or 0
    )
    return {
        "jobs_by_status": jobs,
        "jobs_pending": jobs.get("pending", 0) + jobs.get("FAILED_RETRYABLE", 0),
        "jobs_failed": jobs.get("FAILED_FINAL", 0),
        "review_rate": reviews / total if total else None,
        "action_success_rate": applied / attempted if attempted else None,
        "duplicate_prevented": db.scalar(
            select(func.count()).select_from(Audit).where(Audit.result == "duplicate")
        ),
        "reminder_delivery_status": dict(
            db.execute(
                select(Notification.status, func.count()).group_by(Notification.status)
            ).all()
        ),
        "sources": db.scalar(select(func.count()).select_from(Source)),
        "accounts": [
            {
                "id": a.id,
                "sync_lag_seconds": int(utc() - a.settings["last_success"])
                if a.settings.get("last_success")
                else None,
                "consecutive_failures": a.settings.get("failures", 0),
            }
            for a in db.scalars(select(Account))
        ],
        "model_usage": [
            {"account": r.account_id, **r.payload}
            for r in db.scalars(select(Cursor).where(Cursor.status == "usage"))
        ],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["metrics", "replay", "expire-raw"])
    p.add_argument("--job")
    p.add_argument("--account")
    p.add_argument("--days", type=int)
    args = p.parse_args()
    with Session.begin() as db:
        if args.action == "metrics":
            print(json.dumps(metrics(db), indent=2))
        elif args.action == "replay":
            j = db.get(Job, args.job, with_for_update=True) if args.job else None
            if not j or j.status not in {"FAILED_FINAL", "FAILED_RETRYABLE"}:
                p.error("Fehlgeschlagenen Job angeben")
            j.status, j.attempts, j.available = "pending", 0, utc()
            db.add(
                Audit(
                    account_id=j.account_id,
                    source_id=j.source_id,
                    action="replay",
                    result="queued",
                )
            )
        else:
            if not args.account or not args.days or args.days < 1:
                p.error("Konto und Aufbewahrungsdauer fehlen")
            threshold = utc() - args.days * 86400
            for s in db.scalars(
                select(Source)
                .where(
                    Source.account_id == args.account,
                    Source.received_at < threshold,
                    Source.status.not_in(
                        ["RECEIVED", "FAILED_RETRYABLE", "FAILED_FINAL"]
                    ),
                )
                .with_for_update()
            ):
                s.text = ""
                s.meta = {
                    k: v
                    for k, v in s.meta.items()
                    if k not in {"ics", "sender", "subject"}
                }
            db.add(
                Audit(
                    account_id=args.account,
                    source_id="",
                    action="expire_raw",
                    result="completed",
                )
            )


if __name__ == "__main__":
    main()
