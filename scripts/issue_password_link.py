"""Local operator command. Prints the single-use code only to the caller."""
import hashlib
import os
import secrets
import sqlite3
import sys
from contextlib import closing
from time import time


def issue(path):
    code = secrets.token_urlsafe(32)
    digest = hashlib.sha256(code.encode()).hexdigest()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY CHECK(id=1), password_hash TEXT, digest TEXT, expires REAL)")
        db.execute("INSERT INTO owner(id,digest,expires) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET digest=excluded.digest,expires=excluded.expires",
                   (digest, time()+3600))
    return code


if __name__ == "__main__":
    os.umask(0o077)
    print(issue(sys.argv[1]))
