"""Generate installation-specific secrets. Run from the unpacked release."""
import base64
import getpass
import hashlib
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit


def main():
    if Path(".env").exists():
        raise SystemExit("Diese Installation hat bereits eine .env.")
    local = "http://127.0.0.1:8765"
    base = input(f"Öffentliche HTTPS-Adresse oder Enter für {local}: ").strip().rstrip("/") or local
    url = urlsplit(base)
    if base != local and (url.scheme != "https" or not url.hostname or url.username or url.password or url.path or url.query or url.fragment or any(c.isspace() or c in '$#\'"\\' for c in base)):
        raise SystemExit("Bitte eine HTTPS-Adresse ohne Pfad angeben.")
    pw = getpass.getpass("Eigenes Passwort (mindestens 16 Zeichen): ")
    if not 16 <= len(pw) <= 512 or pw != getpass.getpass("Passwort wiederholen: "):
        raise SystemExit("Länge oder Wiederholung des Passworts prüfen.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pw.encode(), salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=64*1024*1024)
    hide_lectures = input("Vorlesungen ausblenden? [j/N] ").strip().casefold()
    if hide_lectures not in {"", "j", "ja", "n", "nein"}:
        raise SystemExit("Bitte mit j oder n antworten.")
    recent = input("Erledigte Uni-Aufgaben wie viele Tage rückwirkend anzeigen? Enter für alle: ").strip()
    if recent and (not recent.isascii() or not recent.isdigit() or len(recent) > 5):
        raise SystemExit("Bitte eine ganze Zahl von 0 bis 99999 eingeben.")
    token = secrets.token_urlsafe(32) if base != local else ""
    values = dict(APP_BASE_URL=base, APP_AUTH_MODE="password", APP_PASSWORD_HASH=f"s1:{salt.hex()}:{digest.hex()}",
                  POSTGRES_PASSWORD=secrets.token_urlsafe(32), POSTGRES_ADMIN_PASSWORD=secrets.token_urlsafe(32),
                  TOKEN_ENCRYPTION_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(), VISION_PRIVATE_LINK=token,
                  VISION_HIDE_LECTURES="true" if hide_lectures in {"j", "ja"} else "false",
                  VISION_TASK_LOOKBACK_DAYS=recent or "all", COMPOSE_PROJECT_NAME="vision-"+secrets.token_hex(6))
    with os.fdopen(os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        for key, value in values.items():
            out.write(f"{key}={value}\n")
    print("Eigener Einstieg:", base + ("/v/" + token if token else "/"))


if __name__ == "__main__":
    main()
