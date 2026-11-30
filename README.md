# Vision selbst hosten

Vision ist ein persönlicher Kalender mit Aufgaben, offenen Entscheidungen, Chatimport und Spracheingabe. Eine Installation ist für eine Person ausgelegt. Sie startet mit leeren Bereichen und eigenen Zugangsdaten.

Du betreibst Vision in eigener Verantwortung. Prüfe automatisch erkannte Termine und Fristen, bevor du dich darauf verlässt. Einzelheiten zu Nutzungsrechten und Haftung findest du in den [Nutzungshinweisen](NUTZUNG.txt).

## Erste Installation

Du brauchst Docker mit Compose v2 und Python 3 auf einem Linux-Server oder Mac. Entpacke das ZIP in ein eigenes Verzeichnis. Öffne dort ein Terminal und führe aus:

```sh
python3 setup.py
docker compose up -d --build
docker compose ps
```

Wähle bei der Einrichtung ein eigenes Passwort und deine Uni-Filter. Mit Enter bleiben Vorlesungen sichtbar und erledigte Uni-Aufgaben aller Zeiträume verfügbar. Du kannst die Auswahl später in der Datei `.env` über `VISION_HIDE_LECTURES` (true/false) und `VISION_TASK_LOOKBACK_DAYS` (Tage oder all) ändern und mit `docker compose up -d` übernehmen. Offene Uni-Aufgaben mit abgelaufener Frist erscheinen weder im Tagesüberblick noch in der aktiven Aufgabenliste. Für einen lokalen Test drücke bei der Adresse Enter und öffne danach http://127.0.0.1:8765. Für dein Handy verwende eine eigene HTTPS-Domain und leite sie mit deinem Reverse Proxy an 127.0.0.1:8765 auf dem Server weiter. Das Setup gibt deinen privaten Einstiegslink aus. Öffne ihn in Safari und wähle **Teilen → Zum Home-Bildschirm**. Teste nach der Anmeldung einen Kalendereintrag und öffne ihn erneut.

PostgreSQL speichert die Daten in einem eigenen Docker-Volume. Das Setup erzeugt für jede Installation einen eigenen Compose-Projektnamen, Datenbankpasswörter und einen Tresorschlüssel. Sichere das Datenbank-Volume und die Datei `.env` geschützt. Für Updates verwende dieselbe `.env` und denselben Projektnamen. `docker compose stop` hält die Dienste an. Der Befehl `docker compose down -v` löscht das Datenvolume.

## Native iPhone-App

Öffne `ios/Vision.xcodeproj` in Xcode. Trage in `ios/Vision.xcconfig` deine Apple-Team-ID unter `DEVELOPMENT_TEAM` und eine eigene eindeutige App-ID unter `VISION_BUNDLE_ID` ein. Xcode verwendet beides auch für die Kalender-Erweiterung. Wähle dein iPhone (iOS 17 oder neuer) und starte die App. Füge den privaten HTTPS-Einstiegslink deiner eigenen Installation ein.

Im Tab **Apple Kalender** kannst du Termine anlegen, freie Zeiten suchen und die heutigen Termine als Live-Aktivität auf dem Sperrbildschirm anzeigen lassen. Termintitel lassen sich separat einblenden. Der automatische WhatsApp-Abgleich überspringt archivierte Chats einschließlich Sprachnachrichten.

## Eigene Konten

Unter **Konten** richtest du deine eigenen Quellen ein. Gmail und Outlook benötigen eine eigene OAuth-App und die Freigabe durch den Kontoinhaber. ISIS und MOSES benötigen einen persönlichen Kalenderfeed oder einen unterstützten Import. Slack benötigt eine Leseberechtigung für den gewählten Kanal. WhatsApp-Chats kannst du als Export importieren. Für ein optionales verknüpftes WhatsApp-Servergerät verwende beim Start und bei Updates:

```sh
docker compose -f compose.yaml -f compose.whatsapp.yaml up -d --build
```

Öffne **Konten → WhatsApp auf dem Server** und bestätige die Kopplung in WhatsApp. Der inoffizielle Client verarbeitet neu zugestellte Nachrichten. WhatsApp kann den Zugriff einschränken. Das Docker-Volume für das Gerät enthält private Sitzungsschlüssel. Zum Widerrufen trenne das Gerät in Vision und in WhatsApp unter **Verknüpfte Geräte**.

Für Mitteilungen öffne Vision über das iPhone-Home-Bildschirm-Symbol (iOS 16.4 oder neuer). Unter **Konten → Erinnerungen auf diesem Handy** kannst du den Empfang freigeben. Vision sendet eine neutrale Testmitteilung und erinnert an bestätigte Termine und offene Aufgaben mit Fälligkeit.

Für die lokale Transkription lege das mehrsprachige whisper.cpp-Modell `ggml-small.bin` im Ordner `.models/` ab. FFmpeg ist im Server-Image enthalten. [Modell herunterladen](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-small.bin)

## Weiterentwickeln

Die Python-API liegt in `backend/`, die Datenquellen in `integrations/` und die React-Oberfläche in `frontend/`. Für die Entwicklung brauchst du Python 3.13 und Node.js 22.12 oder neuer.

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
npm --prefix frontend ci
npm --prefix frontend run build
```
