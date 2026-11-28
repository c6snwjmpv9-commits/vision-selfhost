"""Offline transcription. Audio and decoded samples stay in process pipes."""

import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

LIMIT = 20 * 1024 * 1024
SECONDS = 300
slot = BoundedSemaphore(1)
MODEL = Path(__file__).resolve().parents[1] / ".models/ggml-small.bin"


def transcribe(audio):
    if len(audio) > LIMIT or not audio:
        raise ValueError("Leere oder zu große Audiodatei (maximal 20 MiB).")
    if not MODEL.is_file():
        raise RuntimeError("Das lokale Whisper-Modell fehlt.")
    if not slot.acquire(blocking=False):
        raise RuntimeError("Die Spracherkennung verarbeitet gerade eine Aufnahme.")
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "pipe",
                "-format_whitelist",
                "ogg,mov,mp3,wav,matroska,webm,aac,flac,aiff",
                "-i",
                "pipe:0",
                "-map",
                "0:a:0",
                "-t",
                str(SECONDS + 1),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "pipe:1",
            ],
            input=audio,
            capture_output=True,
            timeout=30,
        )
        if proc.returncode or not proc.stdout:
            raise ValueError("Die Datei enthält keine lesbare Audiospur.")
        if len(proc.stdout) > SECONDS * 32000:
            raise ValueError("Maximal fünf Minuten pro Aufnahme.")
        result = subprocess.run(
            [sys.executable, "-m", "integrations.speech"],
            input=proc.stdout,
            capture_output=True,
            timeout=240,
            cwd=MODEL.parent.parent,
            env={
                **{
                    k: os.environ[k]
                    for k in ("PATH", "LANG", "TMPDIR")
                    if k in os.environ
                },
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        if result.returncode:
            raise RuntimeError("Lokale Transkription fehlgeschlagen.")
        transcript = result.stdout.decode().strip()
        if not transcript:
            raise ValueError("Keine verständliche Sprache erkannt.")
        return transcript
    finally:
        slot.release()


if __name__ == "__main__":
    import numpy as np
    from pywhispercpp.model import Model

    model = Model(
        str(MODEL),
        context_params={"use_gpu": False},
        n_threads=4,
        language="de",
        print_progress=False,
        print_realtime=False,
        print_timestamps=False,
    )
    samples = (
        np.frombuffer(sys.stdin.buffer.read(), dtype="<i2").astype(np.float32) / 32768
    )
    print(" ".join(s.text.strip() for s in model.transcribe(samples)))
