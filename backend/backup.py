"""Consistent encrypted logical snapshot for this single-user schema."""

import argparse, json, os
from pathlib import Path
from cryptography.fernet import Fernet
from sqlalchemy import func, select
from alembic.migration import MigrationContext
from .db import Base, engine


def backup(engine, path, cipher):
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            conn = conn.execution_options(isolation_level="REPEATABLE READ")
        with conn.begin():
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN")
            data = {
                t.name: [dict(r) for r in conn.execute(select(t)).mappings()]
                for t in Base.metadata.sorted_tables
            }
            rev = MigrationContext.configure(conn).get_current_revision()
            if rev is None:
                raise ValueError("Migration fehlt")
    sealed = cipher.encrypt(
        json.dumps({"format": 1, "revision": rev, "tables": data}).encode()
    )
    with os.fdopen(
        os.open(path, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600), "wb"
    ) as f:
        f.write(sealed)
        f.flush()
        os.fsync(f.fileno())


def restore(engine, path, cipher):
    snapshot = json.loads(cipher.decrypt(Path(path).read_bytes()))
    tables = Base.metadata.sorted_tables
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.exec_driver_sql(
                "LOCK TABLE "
                + ", ".join(t.name for t in tables)
                + " IN ACCESS EXCLUSIVE MODE"
            )
        if (
            snapshot["format"] != 1
            or set(snapshot["tables"]) != {t.name for t in tables}
            or snapshot["revision"]
            != MigrationContext.configure(conn).get_current_revision()
        ):
            raise ValueError("Schemaabweichung")
        if any(conn.scalar(select(func.count()).select_from(t)) for t in tables):
            raise ValueError("Restore erfordert eine leere migrierte Datenbank")
        for t in tables:
            if rows := snapshot["tables"][t.name]:
                conn.execute(t.insert(), rows)
        if engine.dialect.name == "postgresql":
            conn.exec_driver_sql(
                "SELECT setval(pg_get_serial_sequence('audit_log','id'), COALESCE(max(id),1), max(id) IS NOT NULL) FROM audit_log"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("file")
    args = parser.parse_args()
    (backup if args.action == "backup" else restore)(
        engine, args.file, Fernet(os.environ["BACKUP_ENCRYPTION_KEY"])
    )
