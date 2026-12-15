# Sentinel MK2

Bewegungserkennung und Videoaufnahme für mehrere **RTSP-Kameras** – **ohne KI, ohne GPU, ohne NPU**.
Läuft auf jedem normalen Linux-Gerät mit Intel/AMD- oder ARM-Prozessor, z. B. einem PC oder Mini-PC
mit **Ubuntu/Debian**, einem **Raspberry Pi** oder einem Router mit **OpenWrt** (GL.iNet Brume 2).
Im dunklen, technischen Design der übrigen Dashboards.

Sentinel MK2 ist die schlanke Fassung von [Sentinel MK1](https://github.com/Scorch1262/Sentinel-MK1):
Die KI-Bilderkennung (Objekte, Gesichter, Personen-Wiedererkennung) ist komplett entfernt, die
Bewegungserkennung, Videoaufnahmen, Speicherorte, MQTT, Alarme und Updates sind geblieben.

**Version: 1.1.0** · Web-Port **8098** · Dienst `sentinel2` · läuft komplett lokal, keine Cloud

![Live-Ansicht mit drei Kameras, Bewegung rot umrahmt](docs/vorschau.png)

## Funktionen

- **Mehrere RTSP-Streams** gleichzeitig (auch HTTP/MJPEG oder Videodateien – alles, was ffmpeg öffnet),
  **mit Benutzer und Kennwort** – Sonderzeichen im Kennwort erlaubt.
  Pro Stream einstellbar: Bilder/s, Bildbreite, RTSP über TCP/UDP/automatisch, „nur Keyframes“,
  „Hardware-Dekoder versuchen“. **Testen** prüft eine Kamera direkt vom Gerät aus.
- **Bewegungserkennung je Stream:** Vergleich mit einem selbst lernenden Hintergrundbild,
  Helligkeitswechsel des ganzen Bildes (Wolken, IR-Umschaltung) werden herausgerechnet,
  einzelne bewegte Bildpunkte (Rauschen, Regen) ignoriert. Mehrere bewegte Bereiche werden im
  Live-Bild **einzeln rot umrahmt**, darunter eine Pegelanzeige mit der Schwelle.
- **Bereiche ausblenden:** Im Kamerabild per Maus oder Finger Felder markieren (Raster 32×18),
  in denen Bewegung ignoriert wird – Bäume, Straße, Nachbargrundstück, Zeitstempel der Kamera.
- **Ereignisse:** Jede Bewegung wird ein Ereignis mit Bild, markiertem Bereich, Dauer und
  bewegter Fläche. Filter nach Stream, Tag, Mindestfläche und „nur mit Video“.
- **Videoschnipsel bei Bewegung** mit **Vorlauf** (Sekunden *vor* der Bewegung), Mindestlänge
  und Verlängerung, solange sich etwas bewegt. H.264/H.265 werden ohne Umrechnen gespeichert –
  praktisch keine Rechenlast.
- **Alarme:** Regeln je Stream oder für alle Streams, z. B. *„Bewegung in der Einfahrt zwischen
  22:00 und 06:00“* oder *„3× Bewegung in 10 min in mindestens 2 Streams“*, mit Mindestfläche und
  Pause nach dem Alarm. Meldung in der Oberfläche (mit Ton), per **MQTT** und/oder **Webhook**.
- **Speicherort wählbar:** Datenordner, **USB-Festplatte**, **Netzwerkspeicher** (SMB/NFS) oder
  eigener Ordner; Loop-Betrieb, Aufbewahrung nach Tagen/MB, Umzug mit Fortschritt, Formatieren.
- **MQTT je Stream** (Bewegung, bewegte Fläche, Aufnahme, erreichbar …) und Speicherfüllstand.
- **System-Monitor eingebunden:** [System-Monitor-MQTT-MK1](https://github.com/Scorch1262/System-Monitor-MQTT-MK1)
  wird unter Einstellungen → System-Monitor direkt von GitHub installiert und dort geöffnet.
- **Updates über GitHub** per Knopf, mit Sicherung und automatischem Rückfall.
- Gerät neu starten / herunterfahren per Knopf. iPhone/iPad-tauglich.

![Ereignisse mit Bild, markiertem Bereich und Video](docs/ereignisse.png)

## Installation

Ein Skript für alle Systeme – es erkennt selbst, ob es auf OpenWrt oder einem normalen Linux läuft:

| System | Ordner | Dienst | Pakete |
|---|---|---|---|
| Ubuntu, Debian, Raspberry Pi OS | `/opt/Sentinel-MK2` | systemd | apt: python3, python3-numpy, ffmpeg |
| OpenWrt (z. B. GL.iNet Brume 2) | `/root/Sentinel-MK2` | procd | opkg: python3, ffmpeg, ffprobe; numpy per pip |
| Fedora / Arch | `/opt/Sentinel-MK2` | systemd | dnf / pacman |

```sh
# direkt von GitHub
wget -O /tmp/install.sh https://raw.githubusercontent.com/Scorch1262/Sentinel-MK2/main/install.sh
sudo sh /tmp/install.sh

# oder ZIP auf das Gerät kopieren und dort:
unzip -o Sentinel-MK2.zip && sudo sh Sentinel-MK2/install.sh
```

Auf dem GL.iNet Brume 2 funktioniert `scp` nur mit `-O`:

```sh
scp -O Sentinel-MK2.zip root@192.168.8.1:/root/
ssh root@192.168.8.1 "cd /root && unzip -o Sentinel-MK2.zip && sh Sentinel-MK2/install.sh"
```

Danach im Browser `http://<geräte-ip>:8098/` öffnen und unter **Einstellungen → Streams** die
Kameras eintragen.

| Befehl | Wirkung |
|---|---|
| `sh install.sh` | installieren / aktualisieren (`config.json` und `data/` bleiben erhalten) |
| `… --port 8098` | Web-Port setzen |
| `… --mit-systemmonitor` / `--ohne-systemmonitor` | System-Monitor mitinstallieren oder nicht (sonst Abfrage) |
| `… --ohne-extras` | keine Pakete für USB-Festplatten und Netzwerkspeicher |
| `… --ohne-firewall` | keine Firewall-Regel (OpenWrt: WAN-Port, Ubuntu: ufw) |
| `sh install.sh uninstall` | Dienst entfernen, Programm und Daten bleiben |
| `journalctl -u sentinel2 -f` / `logread -e sentinel -f` | Protokoll (systemd / OpenWrt) |
| `systemctl restart sentinel2` / `/etc/init.d/sentinel2 restart` | Neustart |

**Umstieg von Sentinel MK1:** Gibt es bei der ersten Installation noch keine `config.json`, aber
eine Sentinel-MK1-Installation auf dem Gerät, übernimmt das Skript deren Kameras und den
MQTT-Zugang (mit eigenem Präfix `sentinel2`). MK1 und MK2 können parallel laufen (eigener Port,
eigener Dienst, eigene Topics).

Ohne Installation testen: `pip install numpy`, ffmpeg installieren, dann `python3 app.py`.

## Wie viel Rechenleistung?

ffmpeg dekodiert jede Kamera und liefert zwei Bilder: ein JPEG in der eingestellten Breite für
Live-Ansicht und Ereignisbilder und ein kleines Graustufenbild (256×144) für die
Bewegungserkennung. Die Auswertung selbst braucht nur 1–3 ms je Bild; die meiste Arbeit ist das
Dekodieren des Videos.

- **Substream** der Kamera eintragen (z. B. 640×360 H.264) – der Hauptstream in 1080p oder 4K
  braucht ein Vielfaches an Rechenleistung.
- **2–5 Bilder/s** reichen für die Bewegungserkennung.
- Auf sehr schwachen Geräten (z. B. Brume 2 mit mehreren Kameras): **„nur Keyframes“** einschalten –
  dann wird nur jedes Schlüsselbild dekodiert (meist 1 je Sekunde).
- **Aufnahmen** kopieren den Kamerastream ohne Umrechnen – auch vom Hauptstream fast ohne Last.
- „Hardware-Dekoder versuchen“ nutzt `ffmpeg -hwaccel auto` (z. B. VAAPI auf Intel). Kommen
  damit keine Bilder, schaltet Sentinel für diesen Stream automatisch zurück.

*Diese Hinweise sind Erfahrungswerte; die tatsächliche Rechenzeit steht unter Einstellungen →
Bewegungserkennung, die CPU-Last in der Kopfzeile.*

## Bewegung einstellen

Unter **Einstellungen → Streams** hat jeder Stream:

| Einstellung | Standard | Bedeutung |
|---|---|---|
| Bewegung ab | 0,5 % | Anteil bewegter Bildfläche (ohne ausgeblendete Bereiche), ab dem es als Bewegung zählt |
| Empfindlichkeit | 18 | Helligkeitsunterschied (0–255), ab dem ein Bildpunkt als bewegt gilt – höher = unempfindlicher |
| nach … Bildern | 2 | so viele Bilder hintereinander mit Bewegung, bis ein Ereignis entsteht |
| Ende nach … s Ruhe | 8 s | Ereignis endet nach so langer Zeit ohne Bewegung |
| Pause | 10 s | Mindestabstand zwischen zwei Ereignissen |
| Bereiche ausblenden | – | Felder, in denen Bewegung ignoriert wird |
| Aufnahme | aus | *bei Bewegung*: Video mit Vorlauf, Länge, Verlängerung, Höchstlänge |

![Bereiche ausblenden](docs/bereiche.png)

Allgemein (Einstellungen → Bewegungserkennung): Analyse-Abstand, wie schnell das Hintergrundbild
lernt (höher = Lichtwechsel werden schneller vergessen, stehengebliebene Dinge verschwinden
schneller), Rauschfilter, Rahmen einzeln oder als einer.

**Tipps gegen Fehlalarme:** Bäume und Büsche ausblenden, Empfindlichkeit auf 25–35 erhöhen,
„Bewegung ab“ auf 1–2 % stellen, „nach … Bildern“ auf 3. In Alarmregeln zusätzlich eine
Mindestfläche setzen.

## Aufnahmen und Vorlauf

- Sentinel öffnet für eine Aufnahme eine eigene Verbindung zur Kamera. H.264/H.265 werden ohne
  Umrechnen in MP4 gespeichert, MJPEG-Kameras werden in H.264 umgerechnet.
- **Vorlauf** (Standard 5 s): Für jeden Stream mit Aufnahme läuft ein kleiner Ringpuffer im
  Arbeitsspeicher (`/dev/shm`), ffmpeg kopiert den Kamerastream in 2-s-Stücke. Bei Bewegung werden
  die Stücke ab „Bewegung minus Vorlauf“ gesichert und zu einer MP4 zusammengefügt. Speicherbedarf
  etwa Vorlauf × Bitrate (5 s bei 4 Mbit/s ≈ 3 MB). Vorlauf 0 = kein Puffer.
- **Länge** = Mindestlänge; mit *verlängern, solange Bewegung* läuft die Aufnahme bis 5 s Ruhe oder
  bis zur **Höchstlänge**. Bei Dauerbewegung folgt direkt der nächste Schnipsel.
- H.265-Videos spielen nicht alle Browser ab – dann herunterladen (z. B. VLC).

## Alarme

| Feld | Bedeutung |
|---|---|
| Stream | ein bestimmter Stream oder alle |
| Mindestfläche | nur Bewegungen ab so viel % Bildfläche (0 = Schwelle des Streams) |
| Mindestens … Bewegungen innerhalb von … Minuten | 1 = jede Bewegung löst aus |
| in mindestens … Streams | z. B. 2 = Bewegung in zwei verschiedenen Kameras |
| nur zwischen … und … Uhr | leer = immer; über Mitternacht möglich (22:00–06:00) |
| Pause nach Alarm | so lange löst dieselbe Regel nicht erneut aus |
| Meldung | Oberfläche (immer), Ton im Browser, MQTT, Webhook (JSON per POST) |

## MQTT

| Topic | Inhalt |
|---|---|
| `sentinel2/motion` | Bewegung erkannt: `{"event": 12, "stream": "s1", "stream_name": "Einfahrt", "area": 2.4, "time": "…", "img": "/files/…"}` |
| `sentinel2/clip` | Video fertig: `{"event": 12, "clip": "/clips/2026-12-15/084602_s1.mp4", "duration": 12.7}` |
| `sentinel2/alarm` | `{"alarm": "...", "stream_name": "Einfahrt", "count": 3, "streams": ["Einfahrt","Hof"], "area": 4.1, "text": "...", "time": "…"}` |
| `sentinel2/test` | Testnachricht |

Präfix `sentinel2` ist änderbar. Bilder und Videos sind unter `http://<geräte-ip>:8098` + Pfad abrufbar.

### Zustand je Stream

Jeder Stream hat unter seinem Namen eigene Topics (Leerzeichen und `/ + #` werden zu `_`).
Gesendet wird bei jeder Änderung (geprüft jede Sekunde) und alle 60 s komplett, ohne *retain*.

| Topic `sentinel2/stream/<Name>/…` | Wert |
|---|---|
| `erreichbar` | `1` = Kamera liefert Bilder, `0` = nicht erreichbar |
| `status` | `live`, `verbinde`, `getrennt`, `pausiert`, `deaktiviert` |
| `bewegung` | `1` = gerade Bewegung über der Schwelle, sonst `0` |
| `bewegung_flaeche` | bewegte Bildfläche in % |
| `letzte_bewegung` | Zeitpunkt der letzten Bewegung (ISO) |
| `aufnahme` / `aufnahme_modus` | `1` = Video läuft / `aus`, `bewegung` |
| `vorlauf_puffer` | `1` = Vorlauf-Puffer läuft |
| `analyse` | `bewegung`, `aus` |
| `bilder_s`, `fehler`, `name`, `json` | Bilder je Sekunde, letzte Fehlermeldung, Anzeigename, alles als JSON |

### Füllstand der Speicherorte

Alle 5 s (einstellbar): `sentinel2/speicher/<Ort>/frei_gb`, `belegt_gb`, `gesamt_gb`,
`belegt_prozent`, `frei_prozent`, `erreichbar`, `aktiv`, `name`, `pfad`, `json`.

## Speicherort für Bilder und Videos

**Einstellungen → Speicherort für Bilder und Videos:** Datenordner, USB-Festplatte/-Stick
(Sentinel bindet sie selbst ein, auch nach einem Neustart; ext4, exFAT, NTFS, FAT32),
Netzwerkspeicher per **SMB** (Windows, Fritzbox, Synology, QNAP) oder **NFS**, eigener Ordner.

- Ist das Ziel nicht erreichbar, speichert Sentinel vorübergehend im Datenordner und versucht es
  alle 2 Minuten erneut; solange wird **nichts gelöscht**.
- **Loop-Betrieb:** Speicher bis auf eine Reserve füllen, dann laufend die ältesten Ereignisse löschen.
- **Bestand neu einlesen**, **Umzug** mit Fortschritt, **Laufwerk formatieren** (ext4/exFAT).
- Unter OpenWrt installiert `install.sh` die nötigen Pakete (`block-mount`, `kmod-usb-storage`,
  `kmod-fs-ext4`, `kmod-fs-exfat`, `kmod-fs-cifs`, `cifsmount`, `lsblk`, `blkid`). Für NFS dort
  zusätzlich `opkg install kmod-fs-nfs nfs-utils`.

## Kameras mit Benutzer und Kennwort

Je Stream gibt es unter **Einstellungen → Streams** die Felder **Anmeldung: Benutzer / Kennwort**.
Die URL wird dann ohne Zugangsdaten eingetragen, z. B. `rtsp://192.168.200.50:554/stream2`.

- **Sonderzeichen** im Kennwort (`@ : / # % ?` oder Umlaute) sind erlaubt. Sentinel setzt die Zugangsdaten
  beim Verbinden %-kodiert in die Adresse ein (`rtsp://benutzer:Ge%40heim%231@…`); ffmpeg dekodiert sie
  wieder und meldet sich per Basic- oder Digest-Anmeldung an der Kamera an.
- Wer die Zugangsdaten wie gewohnt **in die URL** schreibt (`rtsp://admin:Ge@heim#1@192.168.200.50/…`),
  bekommt sie beim Verlassen des Feldes automatisch in die beiden Felder übernommen – auch mit
  unkodierten Sonderzeichen. Von Sentinel MK1 übernommene Kameras werden beim Start ebenso umgestellt.
- Das Kennwort steht im Klartext nur in `config.json` auf dem Gerät. Oberfläche, API und Protokoll zeigen
  `********` bzw. `***`. Ein unverändertes Kennwort bleibt beim Speichern erhalten.
- **Testen** nutzt dieselben Zugangsdaten; `401` heißt Benutzer oder Kennwort falsch.
- Tipp: in der Kamera einen eigenen Benutzer nur mit Leserechten für Sentinel anlegen.

## Kamera wird nicht angezeigt

Unter **Einstellungen → Streams** prüft **Testen** Schritt für Schritt: Erreichbarkeit, RTSP-Antwort
(`401` = Passwort falsch, `404` = Pfad falsch, `503` = Kamera noch nicht bereit), Videodaten über
TCP und über UDP, ffprobe. **RTSP: automatisch** verbindet zuerst über TCP und wechselt auf UDP,
wenn darüber keine Bilder kommen – wie VLC. Manche Kameras erlauben nur wenige gleichzeitige
Verbindungen (Live-Bild + Aufnahme + Vorlauf = bis zu drei) – offene VLC-Fenster schließen.

## Updates über GitHub

Unter **Einstellungen → Updates (GitHub)**: installierte und neueste Version aus
[Scorch1262/Sentinel-MK2](https://github.com/Scorch1262/Sentinel-MK2) samt Änderungen aus
`CHANGELOG.md`. **„Update installieren“** sichert die laufende Version nach `data/backup/`,
kopiert die neuen Programmdateien und startet neu – `config.json`, Datenbank, Bilder und Videos
bleiben. Startet die neue Version zweimal nicht, wird die Sicherung automatisch zurückgespielt.

**Neue Version veröffentlichen:** `VERSION` **und** `VERSION = "…"` in `app.py` erhöhen, einen
Abschnitt `## x.y.z` in `CHANGELOG.md` ergänzen, bei neuen Dateien `MANIFEST` erweitern.
Optional führt eine `update_hook.py` im Repo nach dem Kopieren zusätzliche Schritte aus.

## Dateien

```
app.py                 Start (python3 app.py [--port 8098] [--host 0.0.0.0] [--data ORDNER])
install.sh             Installer für Ubuntu/Debian/Raspberry Pi OS (systemd) und OpenWrt (procd)
requirements.txt       numpy
VERSION
sentinel/
  engine.py            Streams, Bewegungserkennung, Ereignisse, Aufnahmen, Alarme, Aufräumen
  streams.py           Empfang per ffmpeg (JPEG für die Anzeige + 256×144 Graustufen für die Erkennung)
  recorder.py          Videoschnipsel mit Vorlauf-Ringpuffer (ffmpeg, Kopieren bzw. H.264)
  streamtest.py        Stream-Test: Netzwerk, RTSP-Antworten, Empfang über TCP und UDP
  storage.py           Speicherort: Datenordner, USB-Festplatte, Netzwerkspeicher (SMB/NFS)
  store.py             SQLite-Datenbank (Ereignisse, Alarmregeln, Alarmverlauf)
  web.py               Webserver + JSON-API (nur Python-Standardbibliothek)
  updater.py           Updates aus dem GitHub-Repo (Sicherung, Installation, Neustart)
  sysmon.py            Einbindung System-Monitor-MQTT-MK1 (systemd und procd)
  sysinfo.py           Geräteerkennung, CPU-Last, Temperatur, RAM
  config.py, mqtt.py, imaging.py
static/                Weboberfläche (HTML/CSS/JS)
docs/                  Bilder für diese Anleitung
CHANGELOG.md           Änderungen je Version (wird beim Update angezeigt)
MANIFEST               Dateiliste für Updates ohne Archiv-Download
```

Laufzeitdaten (nicht im Repo): `config.json`, `data/sentinel.db`, `data/snaps/JJJJ-MM-TT/`,
`data/clips/JJJJ-MM-TT/`, `data/backup/`, `.pylibs/` (numpy unter OpenWrt).

## Hinweis Datenschutz

Kameras nur auf eigenem Grundstück betreiben, keine öffentlichen Flächen oder Nachbargrundstücke
erfassen (dafür gibt es *Bereiche ausblenden* – die Kamera zeichnet trotzdem auf, nur die
Auswertung ignoriert sie; besser die Kamera selbst ausrichten bzw. deren Privatzonen nutzen),
Betroffene informieren und die Aufbewahrungsdauer knapp halten.

## Lizenz

MIT (siehe `LICENSE`).
