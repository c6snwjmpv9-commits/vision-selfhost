"""Recognize academic obligations independently of evidence for their deadline."""

import os
import re


def category(text):
    if re.search(
        r"prüfungs[ -]?anmeldung|klausur[ -]?anmeldung|anmeldung (?:zur|für (?:die|eine)) (?:prüfung|klausur)",
        text,
        re.I,
    ):
        return "exam_registration"
    if re.search(
        r"protokoll[ -]?abgabe|abgabe.{0,30}protokoll|(?:labor|versuchs|praktikums)protokoll|protokoll.{0,25}(?:einreichen|abgeben)",
        text,
        re.I,
    ):
        return "report"
    if re.search(r"hausaufgabe|übungsblatt|aufgabenblatt|homework", text, re.I):
        return "homework"
    return None


def is_closing(text):
    return bool(
        re.search(
            r"abgabefrist|anmeldefrist|anmeldeschluss|endet|schließt|spätestens|fällig|deadline|\bbis\b|abgabe",
            text,
            re.I,
        )
    )


def is_opening(text):
    return bool(
        re.search(
            r"beginn|start|öffnet|freigabe|ausgabe|bereitgestellt|verfügbar ab|\bab dem\b",
            text,
            re.I,
        )
    )


def lecture_only(title):
    if os.getenv("VISION_HIDE_LECTURES", "true").lower() != "true":
        return False
    lecture = re.search(r"vorlesung|\bvl(?=\b|\d)|\blectures?\b", title, re.I)
    obligation = re.search(r"hausaufgabe|abgabe|fällig|einreichen|prüfungs?|klausur|labor|praktikum|protokoll", title, re.I)
    return bool(lecture and not obligation)
