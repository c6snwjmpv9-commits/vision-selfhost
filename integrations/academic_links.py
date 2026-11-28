"""Link ISIS mail only when the operator paired accounts and evidence agrees."""

import re
from sqlalchemy import select
from backend.db import Account, Source, Task
from .isis import safe_link


def assignment_url(text):
    urls = {
        safe_link(m)
        for m in re.findall(r"https://isis\.tu-berlin\.de/mod/[^\s<>\"]+", text)
    }
    urls = {u for u in urls if u and "?id=" in u}
    return next(iter(urls)) if len(urls) == 1 else None


def canonical_deadline(db, source, account, due):
    if source.source_type != "mail" or account.context != "university" or not due:
        return None
    target_id = account.settings.get("isis_account")
    target = db.get(Account, target_id) if target_id else None
    url = assignment_url(source.text)
    if (
        not target
        or target.context != "university"
        or target.provider != "isis"
        or not url
    ):
        return None
    from datetime import datetime

    matches = []
    for row in db.scalars(
        select(Source).where(
            Source.account_id == target.id, Source.source_type == "isis"
        )
    ):
        candidate = row.meta.get("due")
        if (
            row.meta.get("source_url") == url
            and candidate
            and datetime.fromisoformat(candidate) == datetime.fromisoformat(due)
        ):
            matches.append(row)
    return matches[0].id if len(matches) == 1 else None


def reconcile_mail_tasks(db, isis_source):
    url = isis_source.meta.get("source_url")
    if not url:
        return
    for account in db.scalars(select(Account).where(Account.context == "university")):
        if account.settings.get("isis_account") != isis_source.account_id:
            continue
        for task in db.scalars(
            select(Task).where(
                Task.account_id == account.id, Task.status.in_(["open", "unknown"])
            )
        ):
            source = db.get(Source, task.source_id)
            if (
                canonical_deadline(db, source, account, task.payload.get("due"))
                == isis_source.id
            ):
                task.status = "linked"
                task.payload = {**task.payload, "canonical_source_id": isis_source.id}
