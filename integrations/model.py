"""Explicit per-account opt-in, bounded excerpts and prepaid per-call budgets."""

import json, os, re
from datetime import datetime, timezone
from pathlib import Path
import httpx
from backend.db import Cursor, key
from backend.extraction import Extraction, LocalModel

PROMPT = (
    (Path(__file__).resolve().parents[1] / "prompts/B-v1.txt")
    .read_text()
    .split("Schema (konzeptionell)")[0]
)


class CachedModel:
    external = False

    def __init__(self, name, result):
        self.name = name
        self.result = result

    def extract(self, *args):
        return self.result


def configured(db, source, account):
    settings = account.settings
    if os.getenv("MODEL_PROVIDER") != "anthropic" or not settings.get("external_ai"):
        return LocalModel()
    complex_case = account.context == "business" and re.search(
        r"fehler|funktioniert nicht|ausfall|defekt", source.text, re.I
    )
    model = (os.getenv("MODEL_REASONER") if complex_case else None) or os.environ[
        "MODEL_CLASSIFIER"
    ]
    # Only operator-approved, bounded excerpts qualify for external processing.
    approved = settings.get("model_excerpt_chars", 0)
    if not isinstance(approved, int) or not 1 <= approved <= 4000:
        return LocalModel()
    excerpt = source.text[:approved]
    if re.search(
        r"https?://\S*[?&](?:token|auth|key|userid|authtoken)=|-----BEGIN .*PRIVATE KEY|Bearer\s+\S+",
        excerpt,
        re.I,
    ):
        return LocalModel()
    cache = key(
        account.id, source.content_hash, source.received_at, model, "B-v1", approved
    )
    saved = db.get(Cursor, cache)
    if saved:
        return CachedModel(model, Extraction.model_validate(saved.payload["result"]))
    # Reserve independently so retries after worker failure cannot exceed the cap.
    # The PostgreSQL worker is the only supported external-model execution path.
    if db.bind.dialect.name != "postgresql":
        return LocalModel()
    from sqlalchemy.orm import Session

    period = datetime.now(timezone.utc).strftime("%Y-%m")
    slot = key(account.id, period, "model-usage")
    with Session(db.bind) as billing, billing.begin():
        from sqlalchemy import text

        billing.execute(
            text("SELECT pg_advisory_xact_lock(:id)"), {"id": int(slot[:15], 16)}
        )
        usage = billing.get(Cursor, slot)
        count = usage.payload["reserved_calls"] if usage else 0
        if count >= min(int(settings.get("monthly_model_calls", 0)), 10000):
            return LocalModel()
        if not usage:
            usage = Cursor(id=slot, account_id=account.id, status="usage")
            billing.add(usage)
        usage.payload = {"reserved_calls": count + 1, "month": period, "model": model}
    payload = {
        "model": model,
        "max_tokens": 1200,
        "system": PROMPT
        + "\nVerwende dieses verbindliche Ausgabeschema: "
        + json.dumps(Extraction.model_json_schema()),
        "messages": [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "SOURCE_DATA": excerpt,
                        "source_time": datetime.fromtimestamp(
                            source.received_at, timezone.utc
                        ).isoformat(),
                        "timezone": "Europe/Berlin",
                        "context": account.context,
                    },
                    ensure_ascii=False,
                ),
            }
        ],
    }
    r = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": os.environ["MODEL_API_KEY"],
            "anthropic-version": "2023-06-01",
        },
        json=payload,
        timeout=35,
    )
    if not r.is_success:
        raise RuntimeError("Modellaufruf fehlgeschlagen")
    response = r.json()
    result = Extraction.model_validate_json(response["content"][0]["text"])
    db.add(
        Cursor(
            id=cache,
            account_id=account.id,
            payload={"result": result.model_dump(), "usage": response.get("usage", {})},
            status="model-cache",
        )
    )
    return CachedModel(model, result)
