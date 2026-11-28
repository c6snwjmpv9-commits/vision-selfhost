"""Find explicit locations and German street addresses in authorized source text."""

import re
from collections import defaultdict

STREET = re.compile(
    r"\b(?:[A-ZÄÖÜ][\wÄÖÜäöüß.-]*(?i:straße|strasse|str\.|weg|allee|platz|gasse|ring|ufer|damm)|(?:[A-ZÄÖÜ][\w.-]+(?:er|en)|Am|An der|Unter den)\s+[A-ZÄÖÜ][\w.-]+)\s+\d{1,4}[a-zA-Z]?(?:\s*[-–/]\s*\d{1,4}[a-zA-Z]?)?\b(?:,?\s+\d{5}\s+[A-ZÄÖÜ][\w.-]+(?:[- ][A-ZÄÖÜ][\w.-]+)?)?"
)
LABEL = re.compile(
    r"(?im)(?:^|[;\n])\s*(?:ort|treffpunkt|adresse|location)\s*:\s*([^\n;]{1,220})"
)


def details(text, location=None):
    label = location or next((m[1].strip() for m in LABEL.finditer(text)), None)
    hits = list(dict.fromkeys(m[0] for m in STREET.finditer(label or text)))
    if len(hits) > 1:
        return None
    address = hits[0] if hits else None
    name = label
    if label and address:
        name = label[: label.index(address)].strip(" ,–-") or None
    if not (address or name):
        return None
    return {"name": name, "address": address, "basis": "Quelle"}


def index(sources):
    known = defaultdict(set)
    for src in sources:
        place = details(src.text, src.meta.get("location"))
        if place and place["name"] and place["address"]:
            known[(src.account_id, place["name"].casefold())].add(place["address"])
    return known


def resolve(place, account, known):
    if place and place["name"] and not place["address"]:
        matches = known.get((account, place["name"].casefold()), set())
        if len(matches) == 1:
            return {
                **place,
                "address": next(iter(matches)),
                "basis": "Frühere Ortsangabe im selben Konto",
            }
    return place
