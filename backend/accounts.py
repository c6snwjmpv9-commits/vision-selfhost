"""Operator CLI for isolated accounts. Never prints credentials."""

import argparse, getpass, re
from .db import Account, Secret, Session
from sqlalchemy import select
from integrations.oauth import save


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        choices=[
            "register",
            "pause",
            "enable-read",
            "enable-calendar",
            "disable-calendar",
            "allow-model",
            "revoke",
            "set-feed",
            "list",
        ],
    )
    p.add_argument("id", nargs="?")
    p.add_argument("--context", choices=["private", "business", "university", "work"])
    p.add_argument("--provider", choices=["gmail", "graph", "google-calendar", "isis"])
    p.add_argument("--calendar-account")
    p.add_argument("--calendar-id")
    p.add_argument("--isis-account")
    p.add_argument("--signature")
    p.add_argument("--language", choices=["de", "en"])
    p.add_argument("--pdf-text", action="store_true")
    p.add_argument("--trusted-event-label")
    p.add_argument("--model-calls", type=int, default=0)
    p.add_argument("--excerpt-chars", type=int, default=0)
    args = p.parse_args()
    with Session.begin() as db:
        if args.action == "list":
            from .views import accounts

            for a in accounts(db):
                print(a["id"], a["context"], a["provider"], a["read_enabled"])
            return
        if not args.id or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", args.id):
            p.error("Eindeutige Konto-ID erforderlich")
        a = db.get(Account, args.id, with_for_update=True)
        if args.action == "register":
            if a or not args.context or not args.provider:
                p.error("Neue ID, Kontext und Provider erforderlich")
            cfg = {"read_enabled": False, "auto_calendar": False, "external_ai": False}
            if args.isis_account:
                target = db.get(Account, args.isis_account)
                if (
                    args.context != "university"
                    or not target
                    or target.context != "university"
                    or target.provider != "isis"
                ):
                    p.error("Zugehöriges ISIS-Konto erforderlich")
                cfg["isis_account"] = target.id
            cfg.update(
                signature=args.signature or "",
                language=args.language or "de",
                pdf_text=args.pdf_text,
            )
            if args.trusted_event_label:
                cfg["trusted_event_label"] = args.trusted_event_label
            if args.calendar_id:
                cfg["calendar_id"] = args.calendar_id
            db.add(
                Account(
                    id=args.id,
                    context=args.context,
                    provider=args.provider,
                    settings=cfg,
                )
            )
            return
        if not a:
            p.error("Konto fehlt")
        cfg = dict(a.settings)
        if args.action == "enable-read":
            cfg.update(read_enabled=True, next_sync=0)
        elif args.action in {"pause", "revoke"}:
            cfg.update(read_enabled=False, auto_calendar=False, external_ai=False)
            if args.action == "revoke":
                for row in db.scalars(select(Secret).where(Secret.account_id == a.id)):
                    db.delete(row)
        elif args.action == "enable-calendar":
            target = db.get(Account, args.calendar_account or "")
            if (
                not target
                or target.context != a.context
                or target.provider != "google-calendar"
                or not target.settings.get("read_enabled")
                or not args.calendar_id
            ):
                p.error(
                    "Freigegebenes Zielkonto im selben Kontext und Kalender-ID erforderlich"
                )
            cfg.update(
                auto_calendar=True,
                calendar_data_approved=True,
                calendar_account=target.id,
                calendar_id=args.calendar_id,
            )
        elif args.action == "disable-calendar":
            cfg.update(auto_calendar=False)
        elif args.action == "allow-model":
            if not (1 <= args.model_calls <= 10000 and 1 <= args.excerpt_chars <= 4000):
                p.error("Begrenzte Modellaufrufe und Auszugslänge erforderlich")
            cfg.update(
                external_ai=True,
                monthly_model_calls=args.model_calls,
                model_excerpt_chars=args.excerpt_chars,
            )
        elif args.action == "set-feed":
            if a.provider != "isis":
                p.error("ISIS-Konto erforderlich")
            save(
                db,
                a,
                "isis-url",
                {"url": getpass.getpass("Autorisierte HTTPS-Feed-Adresse: ")},
            )
        a.settings = cfg


if __name__ == "__main__":
    main()
