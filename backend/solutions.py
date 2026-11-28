"""Local, source-based next steps and handoffs for open work."""
import re

from .db import Approval, Case, Task


def suggestion(item, source):
    if not isinstance(item, (Task, Case, Approval)) or item.status not in {"open", "pending", "unknown"}:
        return None
    data = item.payload
    title = data.get("title") or "Offene Aufgabe"
    evidence = data.get("evidence") or "\n".join(data.get("facts") or []) or (source.text if source else "")
    evidence = evidence[:1200]
    meta = source.meta if source else {}
    contact = meta.get("thread_title") or meta.get("sender")
    body = None
    if isinstance(item, Case):
        action = "Den gemeldeten Fehler unter denselben Bedingungen nachstellen, den ersten fehlschlagenden Schritt eingrenzen und die Korrektur mit demselben Ablauf prüfen."
        if re.search(r"kontaktformular|formular", evidence, re.I):
            action = "Das Formular mit einer Testnachricht absenden. Anhand der Antwort des Servers und des Maileingangs prüfen, ob die Übermittlung oder die Zustellung scheitert."
    elif isinstance(item, Approval):
        action = "Den vorgeschlagenen Zeitpunkt mit der Originalnachricht abgleichen und über die Terminfreigabe entscheiden."
    elif data.get("academic_kind") == "report":
        action = "Die geforderten Versuchsergebnisse und die Auswertung mit der Protokollvorlage abgleichen, anschließend das fertige Protokoll im Kurs einreichen."
    elif data.get("academic_kind") == "homework":
        action = "Das Aufgabenblatt öffnen, die Teilaufgaben bearbeiten und die Ergebnisse im geforderten Format zur Abgabe zusammenstellen."
    elif data.get("academic_kind") == "exam_registration":
        action = "Im Prüfungsportal den Anmeldestatus kontrollieren. Ist die Anmeldung offen, Modul und Prüfungstermin prüfen und die Bestätigung sichern."
    elif contact and re.search(r"termin|treffen|rückmeldung|schreiben", title, re.I):
        subject = title.casefold()
        topic = re.search(r"\bTermin (?:für|wegen) (.+?)(?: mit .+? klären| vereinbaren| abstimmen|$)", title, re.I)
        if topic:
            body = f"Hallo! Wann passt dir ein Termin für {topic[1]}? Sag mir gerne einen Tag und eine Uhrzeit."
        elif "treffen" in subject:
            body = "Hey, ich wollte mich wegen unseres Treffens melden. Welcher Tag passt dir?"
        else:
            body = "Hallo! Wann passt es dir, die offenen Punkte zu besprechen?"
        action = f"{contact} einen konkreten Tag und eine Uhrzeit vorschlagen lassen." if "termin" in subject or "treffen" in subject else f"Bei {contact} nach einem Zeitpunkt für die Rücksprache fragen."
    else:
        action = f"Für „{title}“ die Anforderungen aus dem Quellbeleg zusammentragen und einen ersten bearbeitbaren Entwurf erstellen."
    if data.get("due"):
        action += " Frist laut Quelle: " + str(data["due"]) + "."
    prompt = f"Bearbeite folgenden Auftrag: {title}\n\nNächster Schritt: {action}"
    if evidence:
        prompt += "\n\nQuellbeleg (Zitat):\n" + evidence
    prompt += "\n\nLiefere ein direkt verwendbares Ergebnis. Kennzeichne fehlende Angaben und frage gezielt nach, falls sie die Umsetzung blockieren."
    return {"step": action, "prompt": prompt, "reply": body, "recipient": contact if body else None}
